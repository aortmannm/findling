"""The state database (SQLite): cursors, what is indexed, and the embedding cache.

Everything here can be rebuilt by a full sync, so losing the file costs time, not data.
"""

import sqlite3
import threading
import uuid
from array import array
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from seekloft.migrations import Migration, migrate

_MIGRATIONS: list[Migration] = [
    # 1: the schema from before versioning; IF NOT EXISTS adopts those files.
    [
        """
CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
)
""",
        """
CREATE TABLE IF NOT EXISTS cursors (
    source  TEXT PRIMARY KEY,
    cursor  TEXT NOT NULL
)
""",
        """
CREATE TABLE IF NOT EXISTS items (
    source        TEXT NOT NULL,
    item_id       TEXT NOT NULL,
    content_hash  TEXT NOT NULL,
    PRIMARY KEY (source, item_id)
)
""",
        """
CREATE TABLE IF NOT EXISTS offline (
    seq      INTEGER PRIMARY KEY AUTOINCREMENT,
    source   TEXT NOT NULL,
    item_id  TEXT NOT NULL,
    doc      TEXT,            -- NULL marks a deletion
    vector   BLOB,
    UNIQUE (source, item_id)
)
""",
        """
CREATE TABLE IF NOT EXISTS discovered (
    type        TEXT NOT NULL,
    url         TEXT NOT NULL,
    first_seen  REAL NOT NULL,
    last_seen   REAL NOT NULL,
    dismissed   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (type, url)
)
""",
        """
CREATE TABLE IF NOT EXISTS pass_seen (  -- items an unfinished full sync has yielded
    source   TEXT NOT NULL,
    item_id  TEXT NOT NULL,
    PRIMARY KEY (source, item_id)
)
""",
        """
CREATE TABLE IF NOT EXISTS vectors (
    hash    TEXT PRIMARY KEY,
    vector  BLOB NOT NULL
)
""",
    ],
    # 2: the offline copy's two queues by sequence. Without them, a bundle request
    # reads past every item still waiting for a vector (and its up to 20 KB of text)
    # while holding the state lock, which a large import fills with thousands.
    [
        "CREATE INDEX IF NOT EXISTS offline_published ON offline (seq)"
        " WHERE doc IS NULL OR vector IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS offline_waiting ON offline (seq)"
        " WHERE doc IS NOT NULL AND vector IS NULL",
    ],
]

_BATCH = 500  # stays below SQLite's limit on bound parameters


class StateStore:
    """Thread-safe: the sync engine and the API share one instance."""

    def __init__(self, path: Path | str) -> None:
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute("PRAGMA journal_mode=WAL")
            # With WAL, NORMAL stays consistent after a crash and saves an fsync per
            # commit; at worst the last commits are lost, and a sync redoes them.
            self._db.execute("PRAGMA synchronous=NORMAL")
            migrate(self._db, _MIGRATIONS, name="state")

    # -- meta ----------------------------------------------------------------------------

    def meta(self, key: str) -> str | None:
        return self._one("SELECT value FROM meta WHERE key = ?", key)

    def set_meta(self, key: str, value: str) -> None:
        self._write("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", key, value)

    # -- sources switched off ----------------------------------------------------------------

    def disabled_sources(self) -> set[str]:
        with self._lock:
            rows = self._db.execute("SELECT key FROM meta WHERE key LIKE 'disabled:%'")
            return {str(r[0]).removeprefix("disabled:") for r in rows}

    def set_source_enabled(self, source: str, enabled: bool) -> None:
        if enabled:
            self._write("DELETE FROM meta WHERE key = ?", f"disabled:{source}")
        else:
            self.set_meta(f"disabled:{source}", "1")

    # -- cursors -------------------------------------------------------------------------

    def cursor(self, source: str) -> str | None:
        return self._one("SELECT cursor FROM cursors WHERE source = ?", source)

    def set_cursor(self, source: str, cursor: str | None) -> None:
        """Store the sync position; ``None`` forgets it, so the next sync is a full one."""
        if cursor is None:
            self._write("DELETE FROM cursors WHERE source = ?", source)
        else:
            self._write(
                "INSERT OR REPLACE INTO cursors (source, cursor) VALUES (?, ?)", source, cursor
            )

    # -- an unfinished full sync (bookmarks) ------------------------------------------------

    def bookmark(self, source: str) -> str | None:
        """Where an interrupted full sync of ``source`` continues; None: start over."""
        return self.meta(f"bookmark:{source}")

    def set_bookmark(self, source: str, position: str, seen: Iterable[str]) -> None:
        """Store a bookmark together with the items yielded since the last one."""
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR IGNORE INTO pass_seen (source, item_id) VALUES (?, ?)",
                [(source, item_id) for item_id in seen],
            )
            self._db.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                (f"bookmark:{source}", position),
            )

    def pass_seen(self, source: str) -> set[str]:
        with self._lock:
            rows = self._db.execute("SELECT item_id FROM pass_seen WHERE source = ?", (source,))
            return {row[0] for row in rows}

    def clear_bookmark(self, source: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM pass_seen WHERE source = ?", (source,))
            self._db.execute("DELETE FROM meta WHERE key = ?", (f"bookmark:{source}",))

    # -- indexed items -------------------------------------------------------------------

    def content_hash(self, source: str, item_id: str) -> str | None:
        return self._one(
            "SELECT content_hash FROM items WHERE source = ? AND item_id = ?", source, item_id
        )

    def set_items(self, changes: Iterable[tuple[str, str, str | None]]) -> None:
        """Store ``(source, item_id, content_hash)`` in one transaction; ``None`` forgets."""
        rows = list(changes)
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO items (source, item_id, content_hash) VALUES (?, ?, ?)",
                [r for r in rows if r[2] is not None],
            )
            self._db.executemany(
                "DELETE FROM items WHERE source = ? AND item_id = ?",
                [(source, item_id) for source, item_id, h in rows if h is None],
            )

    def item_ids(self, source: str) -> set[str]:
        with self._lock:
            rows = self._db.execute("SELECT item_id FROM items WHERE source = ?", (source,))
            return {row[0] for row in rows}

    def reset_index_state(self) -> None:
        """Forget everything indexed, every cursor and every cached vector (index rebuilt)."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM items")
            self._db.execute("DELETE FROM cursors")
            self._db.execute("DELETE FROM pass_seen")
            self._db.execute("DELETE FROM meta WHERE key LIKE 'bookmark:%'")
            self._db.execute("DELETE FROM vectors")
            self._db.execute("DELETE FROM offline")
            self._db.execute("DELETE FROM meta WHERE key = 'offline_epoch'")

    # -- offline copy ----------------------------------------------------------------------

    def has_offline(self, source: str, item_id: str) -> bool:
        found = self._one(
            "SELECT 1 FROM offline WHERE source = ? AND item_id = ? AND doc IS NOT NULL",
            source,
            item_id,
        )
        return found is not None

    def offline_doc(self, source: str, item_id: str) -> str | None:
        return self._one(
            "SELECT doc FROM offline WHERE source = ? AND item_id = ? AND doc IS NOT NULL",
            source,
            item_id,
        )

    def put_offline(self, source: str, item_id: str, doc: str, vector: bytes | None) -> None:
        """Store (or replace) an item; it gets the next sequence number.

        Without a vector the item waits for one (``offline_waiting``) and is not in
        bundles yet."""
        with self._lock, self._db:
            self._db.execute(
                "DELETE FROM offline WHERE source = ? AND item_id = ?", (source, item_id)
            )
            self._db.execute(
                "INSERT INTO offline (source, item_id, doc, vector) VALUES (?, ?, ?, ?)",
                (source, item_id, doc, vector),
            )

    def offline_waiting(self, limit: int) -> list[tuple[str, str, str]]:
        """Items in the offline copy still without a vector: (source, item id, doc)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT source, item_id, doc FROM offline"
                " WHERE doc IS NOT NULL AND vector IS NULL ORDER BY seq LIMIT ?",
                (limit,),
            ).fetchall()
        return [(str(r[0]), str(r[1]), str(r[2])) for r in rows]

    def set_offline_vectors(self, rows: Iterable[tuple[str, str, str, bytes]]) -> None:
        """Give waiting items ``(source, item id, doc, vector)`` their vector, which
        publishes them under a new sequence number. An item whose doc changed
        meanwhile keeps waiting for a vector of its new text."""
        with self._lock, self._db:
            for source, item_id, doc, vector in rows:
                gone = self._db.execute(
                    "DELETE FROM offline WHERE source = ? AND item_id = ? AND doc = ?"
                    " AND vector IS NULL",
                    (source, item_id, doc),
                ).rowcount
                if gone:
                    self._db.execute(
                        "INSERT INTO offline (source, item_id, doc, vector) VALUES (?, ?, ?, ?)",
                        (source, item_id, doc, vector),
                    )

    def delete_offline(self, source: str, item_id: str) -> None:
        """Replace an item with a deletion marker, so phones learn it is gone."""
        with self._lock, self._db:
            self._db.execute(
                "DELETE FROM offline WHERE source = ? AND item_id = ?", (source, item_id)
            )
            self._db.execute(
                "INSERT INTO offline (source, item_id, doc, vector) VALUES (?, ?, NULL, NULL)",
                (source, item_id),
            )

    def offline_since(
        self, seq: int, limit: int, sources: Sequence[str]
    ) -> list[tuple[int, str, str, str | None, bytes | None]]:
        """Published rows of ``sources`` after ``seq``."""
        if not sources:
            return []
        marks = ",".join("?" * len(sources))
        with self._lock:
            rows = self._db.execute(
                "SELECT seq, source, item_id, doc, vector FROM offline WHERE seq > ?"  # noqa: S608 - only placeholders
                f" AND source IN ({marks})"
                " AND (doc IS NULL OR vector IS NOT NULL) ORDER BY seq LIMIT ?",
                (seq, *sources, limit),
            ).fetchall()
        return [(int(r[0]), str(r[1]), str(r[2]), r[3], r[4]) for r in rows]

    def offline_count_since(self, seq: int, sources: Sequence[str]) -> int:
        """How many published rows of ``sources`` come after ``seq``."""
        if not sources:
            return 0
        marks = ",".join("?" * len(sources))
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) FROM offline WHERE seq > ?"  # noqa: S608 - only placeholders
                f" AND source IN ({marks})"
                " AND (doc IS NULL OR vector IS NOT NULL)",
                (seq, *sources),
            ).fetchone()
        return int(row[0])

    def offline_epoch(self) -> str:
        """Identifies the current offline copy; new after every reset."""
        epoch = self.meta("offline_epoch")
        if epoch is None:
            epoch = uuid.uuid4().hex
            self.set_meta("offline_epoch", epoch)
        return epoch

    # -- services found by scans ------------------------------------------------------------

    def record_scan(self, found: Iterable[tuple[str, str]], when: float) -> None:
        """Remember what a finished scan found; earlier finds stay (``last_seen`` tells)."""
        with self._lock, self._db:
            for type_name, url in found:
                self._db.execute(
                    "INSERT INTO discovered (type, url, first_seen, last_seen) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT(type, url) DO UPDATE SET last_seen = excluded.last_seen",
                    (type_name, url, when, when),
                )
            self._db.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('last_scan', ?)", (str(when),)
            )

    def discovered(self) -> list[tuple[str, str, float, float]]:
        """``(type, url, first_seen, last_seen)`` of every find not dismissed."""
        with self._lock:
            rows = self._db.execute(
                "SELECT type, url, first_seen, last_seen FROM discovered WHERE dismissed = 0"
                " ORDER BY type, url"
            ).fetchall()
        return [(str(r[0]), str(r[1]), float(r[2]), float(r[3])) for r in rows]

    def dismiss_discovered(self, type_name: str, url: str) -> bool:
        with self._lock, self._db:
            cursor = self._db.execute(
                "UPDATE discovered SET dismissed = 1 WHERE type = ? AND url = ?", (type_name, url)
            )
            return cursor.rowcount > 0

    # -- embedding cache -----------------------------------------------------------------

    def cached_vectors(self, hashes: Iterable[str]) -> dict[str, list[float]]:
        """Vectors already computed for these chunk hashes; unknown hashes are left out."""
        wanted = list(dict.fromkeys(hashes))
        found: dict[str, list[float]] = {}
        with self._lock:
            for start in range(0, len(wanted), _BATCH):
                batch = wanted[start : start + _BATCH]
                marks = ",".join("?" * len(batch))
                query = f"SELECT hash, vector FROM vectors WHERE hash IN ({marks})"  # noqa: S608
                for chunk_hash, blob in self._db.execute(query, batch):
                    found[chunk_hash] = array("f", blob).tolist()
        return found

    def cache_vectors(self, vectors: Mapping[str, Iterable[float]]) -> None:
        rows = [(h, array("f", v).tobytes()) for h, v in vectors.items()]
        with self._lock, self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO vectors (hash, vector) VALUES (?, ?)", rows
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- plumbing ------------------------------------------------------------------------

    def _one(self, sql: str, *params: str) -> str | None:
        with self._lock:
            row = self._db.execute(sql, params).fetchone()
        return None if row is None else str(row[0])

    def _write(self, sql: str, *params: str) -> None:
        with self._lock, self._db:
            self._db.execute(sql, params)
