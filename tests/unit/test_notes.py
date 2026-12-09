"""Tests for the notes storage and API."""

from __future__ import annotations

from findling.auth.store import AuthStore
from findling.notes import CheckItem, NoteStore


def _store() -> tuple[NoteStore, AuthStore]:
    auth = AuthStore(":memory:")
    auth.add_user("alice", "$argon2id$v=19$m=65536,t=3,p=4$aaa$bbb", "admin")
    auth.add_user("bob", "$argon2id$v=19$m=65536,t=3,p=4$aaa$ccc", "user")
    return auth.notes, auth


class TestNoteStore:
    def test_create_and_get(self) -> None:
        store, _ = _store()
        note = store.create(1, "Shopping", [CheckItem("Milk"), CheckItem("Bread")])
        assert note.title == "Shopping"
        assert len(note.items) == 2
        assert note.items[0].text == "Milk"
        got = store.get(note.id, 1)
        assert got is not None
        assert got.id == note.id
        assert got.title == "Shopping"

    def test_list_ordered_by_pinned_then_updated(self) -> None:
        store, _ = _store()
        store.create(1, "A", [])
        b = store.create(1, "B", [], pinned=True)
        store.create(1, "C", [])
        notes = store.list_for(1)
        assert notes[0].id == b.id
        assert notes[0].pinned is True

    def test_update(self) -> None:
        store, _ = _store()
        note = store.create(1, "Shopping", [CheckItem("Milk")])
        updated = store.update(note.id, 1, title="Groceries")
        assert updated is not None
        assert updated.title == "Groceries"
        assert len(updated.items) == 1

    def test_update_items(self) -> None:
        store, _ = _store()
        note = store.create(1, "List", [CheckItem("A")])
        updated = store.update(note.id, 1, items=[CheckItem("A", checked=True), CheckItem("B")])
        assert updated is not None
        assert len(updated.items) == 2
        assert updated.items[0].checked is True

    def test_delete_soft(self) -> None:
        store, _ = _store()
        note = store.create(1, "To delete", [])
        assert store.delete(note.id, 1) is True
        assert store.get(note.id, 1) is None
        assert len(store.list_for(1)) == 0

    def test_changes_since_includes_deleted(self) -> None:
        store, _ = _store()
        note = store.create(1, "Will delete", [])
        t = note.created_at - 1
        store.delete(note.id, 1)
        changes = store.changes_since(1, t)
        assert len(changes) == 1
        assert changes[0].deleted_at is not None

    def test_user_isolation(self) -> None:
        store, _ = _store()
        store.create(1, "User 1 note", [])
        store.create(2, "User 2 note", [])
        assert len(store.list_for(1)) == 1
        assert len(store.list_for(2)) == 1

    def test_all_items_text(self) -> None:
        store, _ = _store()
        store.create(1, "A", [CheckItem("Milk"), CheckItem("Bread")])
        store.create(1, "B", [CheckItem("milk"), CheckItem("Eggs")])
        texts = store.all_items_text(1)
        lower = [t.lower() for t in texts]
        assert "milk" in lower
        assert "bread" in lower
        assert "eggs" in lower
        assert lower.count("milk") == 1

    def test_get_wrong_user(self) -> None:
        store, _ = _store()
        note = store.create(1, "Secret", [])
        assert store.get(note.id, 2) is None

    def test_delete_wrong_user(self) -> None:
        store, _ = _store()
        note = store.create(1, "Mine", [])
        assert store.delete(note.id, 2) is False
        assert store.get(note.id, 1) is not None
