"""Workspaces: one per application (a job, a flat, ...), private to the user who made it.

A workspace holds references to indexed items (the CV version sent, the mails), the
job ad and company notes as its own text, and saved searches. Items stay in their
service; only a reference and the title are stored here, in the auth database, which
is backed up (unlike the index, it can't be rebuilt).
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from findling.errors import FindlingError
from findling.ingest.chunk import chunk_text

ItemRole = Literal["job_ad", "cv", "email", "notes", "other"]
#: The workspace's own texts, which search and Ask cover besides its items.
Part = Literal["job_ad", "notes"]
PARTS: tuple[Part, ...] = ("job_ad", "notes")
PART_LABELS: Mapping[Part, str] = {"job_ad": "Job ad", "notes": "Company notes"}

MAX_WORKSPACES = 200
#: Every item becomes a term of the index filter, so this also bounds its size.
MAX_ITEMS = 500
MAX_SEARCHES = 50

_SNIPPET = 200
_WORD = re.compile(r"\w+")
_TEXT_FIELDS = ("name", "job_url", "job_ad", "notes")


class WorkspaceFullError(FindlingError):
    """A limit is reached; the message says which."""


@dataclass(frozen=True, slots=True)
class WorkspaceItem:
    source: str
    item_id: str
    role: ItemRole
    title: str  # as of when it was added, to name it if the item is gone
    added_at: float


@dataclass(frozen=True, slots=True)
class SavedSearch:
    id: str
    name: str
    #: The search page's URL parameters, e.g. ``q=acme&range=30d`` (ranges stay relative).
    params: str


@dataclass(frozen=True, slots=True)
class Workspace:
    id: str
    name: str
    job_url: str
    job_ad: str
    notes: str
    created_at: float
    updated_at: float
    items: tuple[WorkspaceItem, ...] = ()
    searches: tuple[SavedSearch, ...] = ()

    def item_refs(self) -> frozenset[tuple[str, str]]:
        return frozenset((i.source, i.item_id) for i in self.items)

    def text(self, part: Part) -> str:
        return self.job_ad if part == "job_ad" else self.notes


class WorkspaceStore:
    """Thread-safe storage on the auth store's connection. Every call names the user;
    another user's workspace answers like one that doesn't exist."""

    def __init__(self, db: sqlite3.Connection, lock: threading.Lock) -> None:
        self._db = db
        self._lock = lock

    def create(
        self, user_id: int, name: str, *, job_url: str = "", job_ad: str = "", notes: str = ""
    ) -> Workspace:
        now = time.time()
        workspace_id = uuid.uuid4().hex
        with self._lock, self._db:
            if self._count("workspaces", "user_id", user_id) >= MAX_WORKSPACES:
                raise WorkspaceFullError(f"at most {MAX_WORKSPACES} workspaces")
            self._db.execute(
                "INSERT INTO workspaces"
                " (id, user_id, name, job_url, job_ad, notes, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (workspace_id, user_id, name, job_url, job_ad, notes, now, now),
            )
        return Workspace(workspace_id, name, job_url, job_ad, notes, now, now)

    def list_for(self, user_id: int) -> list[Workspace]:
        """Newest first."""
        return self._load("user_id = ?", (user_id,))

    def get(self, workspace_id: str, user_id: int) -> Workspace | None:
        found = self._load("id = ? AND user_id = ?", (workspace_id, user_id))
        return found[0] if found else None

    def update(self, workspace_id: str, user_id: int, changes: Mapping[str, str]) -> bool:
        """Set the given text fields; the others keep their value."""
        fields = [f for f in _TEXT_FIELDS if f in changes]
        assignments = "".join(f"{f} = ?, " for f in fields)
        with self._lock, self._db:
            cursor = self._db.execute(
                f"UPDATE workspaces SET {assignments}updated_at = ?"  # noqa: S608 - fixed names
                " WHERE id = ? AND user_id = ?",
                (*(changes[f] for f in fields), time.time(), workspace_id, user_id),
            )
            return cursor.rowcount > 0

    def delete(self, workspace_id: str, user_id: int) -> bool:
        with self._lock, self._db:
            cursor = self._db.execute(
                "DELETE FROM workspaces WHERE id = ? AND user_id = ?", (workspace_id, user_id)
            )
            return cursor.rowcount > 0

    def put_item(
        self,
        workspace_id: str,
        user_id: int,
        *,
        source: str,
        item_id: str,
        role: ItemRole,
        title: str,
    ) -> bool:
        """Add an item, or change its role if it is there already."""
        with self._lock, self._db:
            if not self._owns(workspace_id, user_id):
                return False
            known = self._db.execute(
                "SELECT 1 FROM workspace_items"
                " WHERE workspace_id = ? AND source = ? AND item_id = ?",
                (workspace_id, source, item_id),
            ).fetchone()
            if not known and self._count("workspace_items", "workspace_id", workspace_id) >= (
                MAX_ITEMS
            ):
                raise WorkspaceFullError(f"a workspace holds at most {MAX_ITEMS} items")
            self._db.execute(
                "INSERT INTO workspace_items"
                " (workspace_id, source, item_id, role, title, added_at)"
                " VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (workspace_id, source, item_id)"
                " DO UPDATE SET role = excluded.role, title = excluded.title",
                (workspace_id, source, item_id, role, title, time.time()),
            )
            return True

    def remove_item(self, workspace_id: str, user_id: int, source: str, item_id: str) -> bool:
        with self._lock, self._db:
            cursor = self._db.execute(
                "DELETE FROM workspace_items WHERE source = ? AND item_id = ? AND workspace_id IN"
                " (SELECT id FROM workspaces WHERE id = ? AND user_id = ?)",
                (source, item_id, workspace_id, user_id),
            )
            return cursor.rowcount > 0

    def add_search(self, workspace_id: str, user_id: int, name: str, params: str) -> bool:
        with self._lock, self._db:
            if not self._owns(workspace_id, user_id):
                return False
            if self._count("workspace_searches", "workspace_id", workspace_id) >= MAX_SEARCHES:
                raise WorkspaceFullError(f"a workspace holds at most {MAX_SEARCHES} searches")
            self._db.execute(
                "INSERT INTO workspace_searches (id, workspace_id, name, params, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (uuid.uuid4().hex, workspace_id, name, params, time.time()),
            )
            return True

    def remove_search(self, workspace_id: str, user_id: int, search_id: str) -> bool:
        with self._lock, self._db:
            cursor = self._db.execute(
                "DELETE FROM workspace_searches WHERE id = ? AND workspace_id IN"
                " (SELECT id FROM workspaces WHERE id = ? AND user_id = ?)",
                (search_id, workspace_id, user_id),
            )
            return cursor.rowcount > 0

    # -- helpers (the caller holds the lock) ---------------------------------------------

    def _owns(self, workspace_id: str, user_id: int) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM workspaces WHERE id = ? AND user_id = ?", (workspace_id, user_id)
        ).fetchone()
        return row is not None

    def _count(self, table: str, column: str, value: str | int) -> int:
        query = f"SELECT COUNT(*) FROM {table} WHERE {column} = ?"  # noqa: S608 - fixed names
        return int(self._db.execute(query, (value,)).fetchone()[0])

    def _load(self, where: str, values: tuple[Any, ...]) -> list[Workspace]:
        chosen = f"(SELECT id FROM workspaces WHERE {where})"  # noqa: S608 - fixed conditions
        items: dict[str, list[WorkspaceItem]] = {}
        searches: dict[str, list[SavedSearch]] = {}
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM workspaces WHERE {where}"  # noqa: S608 - fixed conditions
                " ORDER BY created_at DESC",
                values,
            ).fetchall()
            for r in self._db.execute(
                f"SELECT * FROM workspace_items WHERE workspace_id IN {chosen}"  # noqa: S608
                " ORDER BY added_at",
                values,
            ):
                items.setdefault(r["workspace_id"], []).append(
                    WorkspaceItem(r["source"], r["item_id"], r["role"], r["title"], r["added_at"])
                )
            for r in self._db.execute(
                f"SELECT * FROM workspace_searches WHERE workspace_id IN {chosen}"  # noqa: S608
                " ORDER BY created_at",
                values,
            ):
                searches.setdefault(r["workspace_id"], []).append(
                    SavedSearch(r["id"], r["name"], r["params"])
                )
        return [
            Workspace(
                id=r["id"],
                name=r["name"],
                job_url=r["job_url"],
                job_ad=r["job_ad"],
                notes=r["notes"],
                created_at=r["created_at"],
                updated_at=r["updated_at"],
                items=tuple(items.get(r["id"], ())),
                searches=tuple(searches.get(r["id"], ())),
            )
            for r in rows
        ]


# -- searching a workspace's own texts -----------------------------------------------------


def _words(query: str) -> list[str]:
    return list(dict.fromkeys(_WORD.findall(query.lower())))


def text_matches(workspace: Workspace, query: str) -> list[tuple[Part, str]]:
    """The own texts that contain every word of ``query`` (as part of a word, too), with
    a snippet around the longest one. The snippet is HTML-free but for ``<mark>``, like
    the index's snippets."""
    words = _words(query)
    found: list[tuple[Part, str]] = []
    for part in PARTS if words else ():
        text = " ".join(workspace.text(part).split())
        spots = [re.search(re.escape(w), text, re.IGNORECASE) for w in words]
        if not all(spots):
            continue
        longest = max((s for s in spots if s), key=lambda s: s.end() - s.start())
        found.append((part, _snippet(text, longest.start(), words)))
    return found


def _snippet(text: str, at: int, words: list[str]) -> str:
    start = max(0, at - 60)
    cut = text[start : start + _SNIPPET]
    pattern = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    marked = re.sub(pattern, lambda m: f"<mark>{m[0]}</mark>", cut, flags=re.IGNORECASE)
    more = "…" if start + _SNIPPET < len(text) else ""
    return f"{'…' if start else ''}{marked}{more}"


def text_passages(workspace: Workspace, question: str) -> list[tuple[Part, str]]:
    """For Ask: from each own text, the chunk that shares the most words with
    ``question`` (long words count more), or its beginning if none does."""
    words = _words(question)
    passages: list[tuple[Part, str]] = []
    for part in PARTS:
        chunks = [c.text for c in chunk_text(workspace.text(part))]
        if chunks:
            # max() keeps the first of equals, so without any match the text's start.
            best = max(chunks, key=lambda c: sum(len(w) for w in words if w in c.lower()))
            passages.append((part, best))
    return passages
