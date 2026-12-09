"""Notes: local checklist notes stored in the auth database, per user.

Each note has a title and a list of checklist items. Notes are soft-deleted
so synced devices learn they are gone.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class CheckItem:
    text: str
    checked: bool = False


@dataclass(frozen=True, slots=True)
class Note:
    id: str
    user_id: int
    title: str
    items: tuple[CheckItem, ...]
    pinned: bool = False
    created_at: float = 0.0
    updated_at: float = 0.0
    deleted_at: float | None = None


def _items_to_json(items: tuple[CheckItem, ...] | list[CheckItem]) -> str:
    return json.dumps([{"text": i.text, "checked": i.checked} for i in items], ensure_ascii=False)


def _items_from_json(raw: str) -> tuple[CheckItem, ...]:
    return tuple(CheckItem(text=d["text"], checked=d["checked"]) for d in json.loads(raw))


def _row_to_note(row: tuple[Any, ...]) -> Note:
    return Note(
        id=str(row[0]),
        user_id=int(row[1]),
        title=str(row[2]),
        items=_items_from_json(str(row[3])),
        pinned=bool(row[4]),
        created_at=float(row[5]),
        updated_at=float(row[6]),
        deleted_at=float(row[7]) if row[7] is not None else None,
    )


class NoteStore:
    """Thread-safe notes storage backed by an existing SQLite connection."""

    def __init__(self, db: sqlite3.Connection, lock: threading.Lock) -> None:
        self._db = db
        self._lock = lock

    def create(
        self,
        user_id: int,
        title: str,
        items: list[CheckItem],
        *,
        pinned: bool = False,
        note_id: str | None = None,
    ) -> Note:
        now = time.time()
        note_id = note_id or uuid.uuid4().hex[:16]
        items_json = _items_to_json(items)
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO notes (id, user_id, title, items, pinned, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET"
                " title=excluded.title, items=excluded.items, pinned=excluded.pinned,"
                " updated_at=excluded.updated_at"
                " WHERE user_id=excluded.user_id",
                (note_id, user_id, title, items_json, int(pinned), now, now),
            )
        return Note(
            id=note_id,
            user_id=user_id,
            title=title,
            items=tuple(items),
            pinned=pinned,
            created_at=now,
            updated_at=now,
        )

    def get(self, note_id: str, user_id: int) -> Note | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id, user_id, title, items, pinned, created_at, updated_at, deleted_at"
                " FROM notes WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
                (note_id, user_id),
            ).fetchone()
        return _row_to_note(row) if row else None

    def list_for(self, user_id: int) -> list[Note]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, user_id, title, items, pinned, created_at, updated_at, deleted_at"
                " FROM notes WHERE user_id = ? AND deleted_at IS NULL"
                " ORDER BY pinned DESC, updated_at DESC",
                (user_id,),
            ).fetchall()
        return [_row_to_note(r) for r in rows]

    def update(
        self,
        note_id: str,
        user_id: int,
        *,
        title: str | None = None,
        items: list[CheckItem] | None = None,
        pinned: bool | None = None,
    ) -> Note | None:
        note = self.get(note_id, user_id)
        if note is None:
            return None
        now = time.time()
        new_title = title if title is not None else note.title
        new_items = tuple(items) if items is not None else note.items
        new_pinned = pinned if pinned is not None else note.pinned
        with self._lock, self._db:
            self._db.execute(
                "UPDATE notes SET title = ?, items = ?, pinned = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ?",
                (new_title, _items_to_json(new_items), int(new_pinned), now, note_id, user_id),
            )
        return Note(
            id=note_id,
            user_id=user_id,
            title=new_title,
            items=new_items,
            pinned=new_pinned,
            created_at=note.created_at,
            updated_at=now,
        )

    def delete(self, note_id: str, user_id: int) -> bool:
        now = time.time()
        with self._lock, self._db:
            cursor = self._db.execute(
                "UPDATE notes SET deleted_at = ?, updated_at = ?"
                " WHERE id = ? AND user_id = ? AND deleted_at IS NULL",
                (now, now, note_id, user_id),
            )
            return cursor.rowcount > 0

    def changes_since(self, user_id: int, since: float) -> list[Note]:
        """Notes changed after ``since`` (including deleted ones), for sync."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, user_id, title, items, pinned, created_at, updated_at, deleted_at"
                " FROM notes WHERE user_id = ? AND updated_at > ?"
                " ORDER BY updated_at",
                (user_id, since),
            ).fetchall()
        return [_row_to_note(r) for r in rows]

    def all_items_text(self, user_id: int) -> list[str]:
        """All distinct checklist item texts across all notes of a user, for suggestions."""
        with self._lock:
            rows = self._db.execute(
                "SELECT items FROM notes WHERE user_id = ? AND deleted_at IS NULL",
                (user_id,),
            ).fetchall()
        seen: set[str] = set()
        result: list[str] = []
        for (items_json,) in rows:
            for item in json.loads(items_json):
                lower = item["text"].strip().lower()
                if lower and lower not in seen:
                    seen.add(lower)
                    result.append(item["text"].strip())
        return result
