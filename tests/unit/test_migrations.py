"""Versioned SQLite schemas: fresh files, files from before versioning, failed upgrades."""

import sqlite3
from pathlib import Path

import pytest

from findling.auth.store import AuthStore
from findling.errors import FindlingError
from findling.migrations import Migration, migrate
from findling.state import StateStore

TWO: list[Migration] = [
    ["CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)"],
    ["ALTER TABLE notes ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0"],
]


def version(db: sqlite3.Connection) -> int:
    return int(db.execute("PRAGMA user_version").fetchone()[0])


def test_a_fresh_database_gets_every_migration() -> None:
    db = sqlite3.connect(":memory:")
    assert migrate(db, TWO, name="test") == 0
    assert version(db) == 2
    db.execute("INSERT INTO notes (body, pinned) VALUES ('x', 1)")


def test_a_database_from_before_versioning_is_adopted_and_upgraded() -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
    db.execute("INSERT INTO notes (body) VALUES ('kept')")
    db.commit()
    assert migrate(db, TWO, name="test") == 0
    assert db.execute("SELECT body, pinned FROM notes").fetchall() == [("kept", 0)]
    assert migrate(db, TWO, name="test") == 2, "nothing left to do"


def test_a_failed_migration_leaves_the_database_as_it_was() -> None:
    db = sqlite3.connect(":memory:")
    migrate(db, TWO[:1], name="test")
    broken: list[Migration] = [*TWO, ["CREATE TABLE extra (id INTEGER)"], ["NOT SQL"]]
    with pytest.raises(sqlite3.OperationalError):
        migrate(db, broken, name="test")
    assert version(db) == 1
    columns = [row[1] for row in db.execute("PRAGMA table_info(notes)")]
    assert columns == ["id", "body"]
    assert db.execute("SELECT name FROM sqlite_master WHERE name = 'extra'").fetchone() is None


def test_a_database_from_a_newer_findling_is_refused() -> None:
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA user_version = 9")
    with pytest.raises(FindlingError, match="newer Findling"):
        migrate(db, TWO, name="test")


def test_state_files_from_before_versioning_keep_their_data(tmp_path: Path) -> None:
    path = tmp_path / "state.sqlite"
    store = StateStore(path)
    store.set_cursor("notes", "2026-03-01")
    store.close()
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version = 0")  # as written by a Findling without versions
    store = StateStore(path)
    assert store.cursor("notes") == "2026-03-01"
    store.close()
    with sqlite3.connect(path) as db:
        assert version(db) >= 1


def test_auth_files_are_versioned(tmp_path: Path) -> None:
    path = tmp_path / "auth.sqlite"
    AuthStore(path).close()
    with sqlite3.connect(path) as db:
        assert version(db) >= 1
