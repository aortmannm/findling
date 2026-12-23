"""Accounts, sessions, API tokens and login throttling in their own SQLite file.

Unlike the state database, this one can't be rebuilt from the sources: back it up.
Session ids and API tokens are random 256-bit values; only their SHA-256 is
stored, so a copy of this file can't be used to sign in.
"""

import hashlib
import json
import secrets
import sqlite3
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from findling.migrations import Migration, migrate
from findling.notes import NoteStore
from findling.workspaces import WorkspaceStore

Role = Literal["admin", "user"]
#: Who sees a source: its owner only, the owner and the users it is shared with, or all.
Visibility = Literal["private", "users", "everyone"]
VISIBILITIES: tuple[Visibility, ...] = ("private", "users", "everyone")
Scope = Literal["search", "ask", "offline", "sources", "admin"]
SCOPES: tuple[Scope, ...] = ("search", "ask", "offline", "sources", "admin")
TOKEN_PREFIX = "rct_"  # noqa: S105 - a marker that makes leaked tokens easy to spot

_MIGRATIONS: list[Migration] = [
    # 1: the schema from before versioning; IF NOT EXISTS adopts those files.
    [
        """
CREATE TABLE IF NOT EXISTS users (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    username         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash    TEXT NOT NULL,
    role             TEXT NOT NULL,
    totp_secret      TEXT,
    totp_enabled     INTEGER NOT NULL DEFAULT 0,
    totp_last        INTEGER NOT NULL DEFAULT -1,
    recovery_hashes  TEXT NOT NULL DEFAULT '[]',
    created          REAL NOT NULL
)
""",
        """
CREATE TABLE IF NOT EXISTS sessions (
    id_hash    TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created    REAL NOT NULL,
    last_seen  REAL NOT NULL,
    agent      TEXT NOT NULL DEFAULT '',
    address    TEXT NOT NULL DEFAULT ''
)
""",
        """
CREATE TABLE IF NOT EXISTS api_tokens (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    hash       TEXT NOT NULL UNIQUE,
    hint       TEXT NOT NULL,
    scopes     TEXT NOT NULL,
    created    REAL NOT NULL,
    last_used  REAL
)
""",
        """
CREATE TABLE IF NOT EXISTS failures (
    key    TEXT PRIMARY KEY,
    count  INTEGER NOT NULL,
    until  REAL NOT NULL
)
""",
        """
CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
)
""",
    ],
    # 2: who owns each source and who else may see it, plus a log of those changes.
    [
        """
CREATE TABLE source_access (
    source      TEXT PRIMARY KEY,
    owner_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    visibility  TEXT NOT NULL,
    created     REAL NOT NULL
)
""",
        """
CREATE TABLE source_shares (
    source   TEXT NOT NULL REFERENCES source_access(source) ON DELETE CASCADE,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (source, user_id)
)
""",
        """
CREATE TABLE audit (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    time      REAL NOT NULL,
    actor_id  INTEGER,
    action    TEXT NOT NULL,
    source    TEXT NOT NULL DEFAULT '',
    detail    TEXT NOT NULL DEFAULT ''
)
""",
    ],
    # 3: notes — local checklist notes per user, for the Notes tab.
    [
        """
CREATE TABLE notes (
    id          TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT NOT NULL DEFAULT '',
    items       TEXT NOT NULL DEFAULT '[]',
    pinned      INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    deleted_at  REAL
)
""",
        "CREATE INDEX notes_user ON notes (user_id, deleted_at, updated_at)",
    ],
    # 4: workspaces. ``user_id`` has no foreign key: in no-login mode it is 0, which no
    # account has; ``delete_user`` removes an account's workspaces.
    [
        """
CREATE TABLE workspaces (
    id          TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL,
    name        TEXT NOT NULL,
    job_url     TEXT NOT NULL,
    job_ad      TEXT NOT NULL,
    notes       TEXT NOT NULL,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
)
""",
        "CREATE INDEX workspaces_user ON workspaces (user_id)",
        """
CREATE TABLE workspace_items (
    workspace_id  TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    source        TEXT NOT NULL,
    item_id       TEXT NOT NULL,
    role          TEXT NOT NULL,
    title         TEXT NOT NULL,
    added_at      REAL NOT NULL,
    PRIMARY KEY (workspace_id, source, item_id)
)
""",
        """
CREATE TABLE workspace_searches (
    id            TEXT PRIMARY KEY,
    workspace_id  TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,
    params        TEXT NOT NULL,
    created_at    REAL NOT NULL
)
""",
        "CREATE INDEX workspace_searches_of ON workspace_searches (workspace_id)",
    ],
]


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class User:
    id: int
    username: str
    role: Role
    password_hash: str
    totp_enabled: bool
    totp_secret: str | None
    totp_last: int
    recovery_hashes: tuple[str, ...]

    @property
    def scopes(self) -> frozenset[Scope]:
        if self.role == "admin":
            return frozenset(SCOPES)
        return frozenset(("search", "ask", "offline", "sources"))


@dataclass(frozen=True, slots=True)
class Session:
    id_hash: str
    user_id: int
    created: float
    last_seen: float
    agent: str
    address: str


@dataclass(frozen=True, slots=True)
class ApiToken:
    id: int
    user_id: int
    name: str
    hint: str
    scopes: frozenset[Scope]
    created: float
    last_used: float | None


@dataclass(frozen=True, slots=True)
class SourceAccess:
    source: str
    #: ``None``: the owner's account was deleted; only admins see the source then.
    owner_id: int | None
    visibility: Visibility
    users: frozenset[int] = frozenset()


@dataclass(frozen=True, slots=True)
class AuditEntry:
    time: float
    actor_id: int | None
    action: str
    source: str
    detail: str


class AuthStore:
    def __init__(self, path: Path | str, *, clock: Any = time.time) -> None:
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self.clock = clock
        with self._lock, self._db:
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.execute("PRAGMA journal_mode = WAL")
            migrate(self._db, _MIGRATIONS, name="auth")
        self._notes: NoteStore | None = None
        self.workspaces = WorkspaceStore(self._db, self._lock)

    @property
    def notes(self) -> NoteStore:
        if self._notes is None:
            self._notes = NoteStore(self._db, self._lock)
        return self._notes

    # -- users -----------------------------------------------------------------------------

    def has_users(self) -> bool:
        return self._row("SELECT 1 FROM users LIMIT 1") is not None

    def add_user(self, username: str, password_hash: str, role: Role) -> User:
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT INTO users (username, password_hash, role, created) VALUES (?, ?, ?, ?)",
                (username, password_hash, role, self.clock()),
            )
        user = self.user(int(cursor.lastrowid or 0))
        assert user is not None
        return user

    def user(self, user_id: int) -> User | None:
        return _user(self._row("SELECT * FROM users WHERE id = ?", user_id))

    def user_by_name(self, username: str) -> User | None:
        return _user(self._row("SELECT * FROM users WHERE username = ?", username))

    def users(self) -> list[User]:
        return [u for u in map(_user, self._rows("SELECT * FROM users ORDER BY id")) if u]

    def delete_user(self, user_id: int) -> None:
        self._write("DELETE FROM workspaces WHERE user_id = ?", user_id)
        self._write("DELETE FROM users WHERE id = ?", user_id)

    def set_password(self, user_id: int, password_hash: str) -> None:
        self._write("UPDATE users SET password_hash = ? WHERE id = ?", password_hash, user_id)

    def set_totp(self, user_id: int, secret: str | None, *, enabled: bool) -> None:
        self._write(
            "UPDATE users SET totp_secret = ?, totp_enabled = ?, totp_last = -1 WHERE id = ?",
            secret,
            int(enabled),
            user_id,
        )

    def set_totp_last(self, user_id: int, counter: int) -> None:
        self._write("UPDATE users SET totp_last = ? WHERE id = ?", counter, user_id)

    def set_recovery(self, user_id: int, hashes: Iterable[str]) -> None:
        self._write(
            "UPDATE users SET recovery_hashes = ? WHERE id = ?", json.dumps(list(hashes)), user_id
        )

    # -- sessions --------------------------------------------------------------------------

    def create_session(self, user_id: int, *, agent: str, address: str) -> str:
        """A new session; returns the id for the cookie (stored only as a hash)."""
        session_id = secrets.token_urlsafe(32)
        now = self.clock()
        self._write(
            "INSERT INTO sessions (id_hash, user_id, created, last_seen, agent, address)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            digest(session_id),
            user_id,
            now,
            now,
            agent[:200],
            address[:64],
        )
        return session_id

    def session(self, session_id: str, *, idle: float, max_age: float) -> Session | None:
        """The live session for this id, touched; expired sessions are deleted."""
        row = self._row("SELECT * FROM sessions WHERE id_hash = ?", digest(session_id))
        if row is None:
            return None
        now = self.clock()
        if now - row["last_seen"] > idle or now - row["created"] > max_age:
            self._write("DELETE FROM sessions WHERE id_hash = ?", row["id_hash"])
            return None
        if now - row["last_seen"] > 60:  # don't write on every request
            self._write("UPDATE sessions SET last_seen = ? WHERE id_hash = ?", now, row["id_hash"])
        return Session(**{**dict(row), "last_seen": now})

    def sessions(self, user_id: int) -> list[Session]:
        rows = self._rows(
            "SELECT * FROM sessions WHERE user_id = ? ORDER BY last_seen DESC", user_id
        )
        return [Session(**dict(r)) for r in rows]

    def delete_session(self, id_hash: str, *, user_id: int | None = None) -> bool:
        sql, params = "DELETE FROM sessions WHERE id_hash = ?", [id_hash]
        if user_id is not None:
            sql += " AND user_id = ?"
            params.append(str(user_id))
        with self._lock, self._db:
            return self._db.execute(sql, params).rowcount > 0

    def delete_sessions(self, user_id: int, *, keep: str | None = None) -> None:
        self._write("DELETE FROM sessions WHERE user_id = ? AND id_hash != ?", user_id, keep or "")

    # -- API tokens ------------------------------------------------------------------------

    def create_token(
        self, user_id: int, name: str, scopes: Iterable[Scope]
    ) -> tuple[ApiToken, str]:
        """A new token; the plain value is returned once and never stored."""
        value = TOKEN_PREFIX + secrets.token_urlsafe(32)
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT INTO api_tokens (user_id, name, hash, hint, scopes, created)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    user_id,
                    name[:100],
                    digest(value),
                    value[-4:],
                    ",".join(sorted(scopes)),
                    self.clock(),
                ),
            )
        token = self._token(self._row("SELECT * FROM api_tokens WHERE id = ?", cursor.lastrowid))
        assert token is not None
        return token, value

    def token(self, value: str) -> ApiToken | None:
        token = self._token(self._row("SELECT * FROM api_tokens WHERE hash = ?", digest(value)))
        if token is not None:
            self._write("UPDATE api_tokens SET last_used = ? WHERE id = ?", self.clock(), token.id)
        return token

    def tokens(self, user_id: int) -> list[ApiToken]:
        rows = self._rows("SELECT * FROM api_tokens WHERE user_id = ? ORDER BY id", user_id)
        return [t for t in map(self._token, rows) if t]

    def delete_token(self, token_id: int, user_id: int) -> bool:
        with self._lock, self._db:
            cursor = self._db.execute(
                "DELETE FROM api_tokens WHERE id = ? AND user_id = ?", (token_id, user_id)
            )
            return cursor.rowcount > 0

    # -- throttling ------------------------------------------------------------------------

    def blocked_until(self, key: str) -> float:
        row = self._row("SELECT until FROM failures WHERE key = ?", key)
        return float(row["until"]) if row else 0.0

    def record_failure(self, key: str, *, free: int, base: float, cap: float) -> None:
        """Count a failed attempt; after ``free`` failures each one doubles the wait."""
        with self._lock, self._db:
            row = self._db.execute("SELECT count FROM failures WHERE key = ?", (key,)).fetchone()
            count = (row["count"] if row else 0) + 1
            wait = 0.0 if count <= free else min(base * 2 ** (count - free - 1), cap)
            self._db.execute(
                "INSERT OR REPLACE INTO failures (key, count, until) VALUES (?, ?, ?)",
                (key, count, self.clock() + wait),
            )

    def clear_failures(self, key: str) -> None:
        self._write("DELETE FROM failures WHERE key = ?", key)

    # -- source access -------------------------------------------------------------------

    def source_access(self) -> dict[str, SourceAccess]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM source_access").fetchall()
            shares = self._db.execute("SELECT source, user_id FROM source_shares").fetchall()
        users: dict[str, set[int]] = {}
        for share in shares:
            users.setdefault(share["source"], set()).add(int(share["user_id"]))
        return {
            r["source"]: SourceAccess(
                source=r["source"],
                owner_id=r["owner_id"],
                visibility=r["visibility"],
                users=frozenset(users.get(r["source"], ())),
            )
            for r in rows
        }

    def first_admin(self) -> User | None:
        return _user(self._row("SELECT * FROM users WHERE role = 'admin' ORDER BY id LIMIT 1"))

    def set_source_access(self, access: SourceAccess, *, actor_id: int | None, action: str) -> None:
        """Create or replace a source's owner, visibility and shares, and log it."""
        users = sorted(access.users) if access.visibility == "users" else []
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO source_access (source, owner_id, visibility, created)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (source) DO UPDATE SET"
                " owner_id = excluded.owner_id, visibility = excluded.visibility",
                (access.source, access.owner_id, access.visibility, self.clock()),
            )
            self._db.execute("DELETE FROM source_shares WHERE source = ?", (access.source,))
            self._db.executemany(
                "INSERT INTO source_shares (source, user_id) SELECT ?, id FROM users WHERE id = ?",
                [(access.source, u) for u in users],
            )
            detail = json.dumps(
                {"owner": access.owner_id, "visibility": access.visibility, "users": users}
            )
            self._audit(actor_id, action, access.source, detail)

    def forget_source(self, source: str, *, actor_id: int | None) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM source_access WHERE source = ?", (source,))
            self._audit(actor_id, "source.removed", source, "")

    def audit_log(self, limit: int = 100) -> list[AuditEntry]:
        rows = self._rows(
            "SELECT time, actor_id, action, source, detail FROM audit ORDER BY id DESC LIMIT ?",
            limit,
        )
        return [AuditEntry(**dict(r)) for r in rows]

    def _audit(self, actor_id: int | None, action: str, source: str, detail: str) -> None:
        """Inside a held lock and transaction."""
        self._db.execute(
            "INSERT INTO audit (time, actor_id, action, source, detail) VALUES (?, ?, ?, ?, ?)",
            (self.clock(), actor_id or None, action, source, detail),
        )

    # -- meta ------------------------------------------------------------------------------

    def meta(self, key: str) -> str | None:
        row = self._row("SELECT value FROM meta WHERE key = ?", key)
        return None if row is None else str(row["value"])

    def set_meta(self, key: str, value: str | None) -> None:
        if value is None:
            self._write("DELETE FROM meta WHERE key = ?", key)
        else:
            self._write("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", key, value)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- plumbing --------------------------------------------------------------------------

    def _token(self, row: sqlite3.Row | None) -> ApiToken | None:
        if row is None:
            return None
        scopes = frozenset(s for s in row["scopes"].split(",") if s in SCOPES)
        return ApiToken(
            id=row["id"],
            user_id=row["user_id"],
            name=row["name"],
            hint=row["hint"],
            scopes=scopes,
            created=row["created"],
            last_used=row["last_used"],
        )

    def _row(self, sql: str, *params: Any) -> sqlite3.Row | None:
        with self._lock:
            row: sqlite3.Row | None = self._db.execute(sql, params).fetchone()
        return row

    def _rows(self, sql: str, *params: Any) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._db.execute(sql, params).fetchall())

    def _write(self, sql: str, *params: Any) -> None:
        with self._lock, self._db:
            self._db.execute(sql, params)


def _user(row: sqlite3.Row | None) -> User | None:
    if row is None:
        return None
    return User(
        id=row["id"],
        username=row["username"],
        role=row["role"],
        password_hash=row["password_hash"],
        totp_enabled=bool(row["totp_enabled"]),
        totp_secret=row["totp_secret"],
        totp_last=row["totp_last"],
        recovery_hashes=tuple(json.loads(row["recovery_hashes"])),
    )
