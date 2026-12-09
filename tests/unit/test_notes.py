"""Tests for the notes storage and API."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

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

    def test_create_with_client_id(self) -> None:
        store, _ = _store()
        note = store.create(1, "Test", [], note_id="custom123")
        assert note.id == "custom123"
        assert store.get("custom123", 1) is not None

    def test_create_upsert_same_id(self) -> None:
        store, _ = _store()
        store.create(1, "V1", [CheckItem("A")])
        store.create(1, "V2", [CheckItem("B"), CheckItem("C")], note_id="same")
        store.create(1, "V1", [CheckItem("A")], note_id="same")
        got = store.get("same", 1)
        assert got is not None
        assert got.title == "V1"

    def test_create_upsert_wrong_user_no_overwrite(self) -> None:
        store, _ = _store()
        store.create(1, "User1", [CheckItem("Secret")], note_id="shared")
        store.create(2, "User2", [CheckItem("Attack")], note_id="shared")
        got = store.get("shared", 1)
        assert got is not None
        assert got.title == "User1"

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

    def test_add_items_one_by_one(self) -> None:
        store, _ = _store()
        note = store.create(1, "Shopping", [])
        items_so_far: list[CheckItem] = []
        for text in ["Milk", "Bread", "Eggs", "Butter", "Cheese"]:
            items_so_far.append(CheckItem(text))
            updated = store.update(note.id, 1, items=items_so_far)
            assert updated is not None
            assert len(updated.items) == len(items_so_far)
        final = store.get(note.id, 1)
        assert final is not None
        assert len(final.items) == 5
        assert [i.text for i in final.items] == ["Milk", "Bread", "Eggs", "Butter", "Cheese"]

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

    def test_changes_since_filters_by_time(self) -> None:
        store, _ = _store()
        store.create(1, "Old", [])
        cutoff = time.time()
        time.sleep(0.01)
        store.create(1, "New", [])
        changes = store.changes_since(1, cutoff)
        assert len(changes) == 1
        assert changes[0].title == "New"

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

    def test_all_items_text_excludes_deleted(self) -> None:
        store, _ = _store()
        note = store.create(1, "A", [CheckItem("Secret")])
        store.delete(note.id, 1)
        assert store.all_items_text(1) == []

    def test_get_wrong_user(self) -> None:
        store, _ = _store()
        note = store.create(1, "Secret", [])
        assert store.get(note.id, 2) is None

    def test_delete_wrong_user(self) -> None:
        store, _ = _store()
        note = store.create(1, "Mine", [])
        assert store.delete(note.id, 2) is False
        assert store.get(note.id, 1) is not None

    def test_update_wrong_user(self) -> None:
        store, _ = _store()
        note = store.create(1, "Mine", [CheckItem("A")])
        result = store.update(note.id, 2, title="Hacked")
        assert result is None
        assert store.get(note.id, 1) is not None
        assert store.get(note.id, 1).title == "Mine"  # type: ignore[union-attr]


class TestNotesAPI:
    """API-level tests via the FastAPI test client."""

    def test_create_and_list(self, client: TestClient) -> None:
        resp = client.post("/api/v1/notes", json={"title": "Shopping", "items": []})
        assert resp.status_code == 201
        note = resp.json()
        assert note["title"] == "Shopping"
        assert note["id"]

        notes = client.get("/api/v1/notes").json()
        assert len(notes) == 1
        assert notes[0]["id"] == note["id"]

    def test_create_with_client_id(self, client: TestClient) -> None:
        resp = client.post("/api/v1/notes", json={"id": "myclientid", "title": "Test", "items": []})
        assert resp.status_code == 201
        assert resp.json()["id"] == "myclientid"

    def test_create_upsert_idempotent(self, client: TestClient) -> None:
        body = {"id": "upsert1", "title": "V1", "items": [{"text": "A", "checked": False}]}
        r1 = client.post("/api/v1/notes", json=body)
        assert r1.status_code == 201
        body["title"] = "V2"
        body["items"] = [{"text": "A", "checked": True}, {"text": "B", "checked": False}]
        r2 = client.post("/api/v1/notes", json=body)
        assert r2.status_code == 201
        got = client.get("/api/v1/notes/upsert1").json()
        assert got["title"] == "V2"
        assert len(got["items"]) == 2

    def test_get_note(self, client: TestClient) -> None:
        note = client.post("/api/v1/notes", json={"title": "X", "items": []}).json()
        got = client.get(f"/api/v1/notes/{note['id']}")
        assert got.status_code == 200
        assert got.json()["title"] == "X"

    def test_get_note_404(self, client: TestClient) -> None:
        assert client.get("/api/v1/notes/nonexistent").status_code == 404

    def test_update_note(self, client: TestClient) -> None:
        note = client.post(
            "/api/v1/notes",
            json={"title": "Before", "items": [{"text": "A", "checked": False}]},
        ).json()
        resp = client.put(
            f"/api/v1/notes/{note['id']}",
            json={
                "title": "After",
                "items": [{"text": "A", "checked": True}, {"text": "B", "checked": False}],
            },
        )
        assert resp.status_code == 200
        got = resp.json()
        assert got["title"] == "After"
        assert len(got["items"]) == 2
        assert got["items"][0]["checked"] is True

    def test_update_partial(self, client: TestClient) -> None:
        note = client.post(
            "/api/v1/notes",
            json={"title": "Title", "items": [{"text": "A", "checked": False}]},
        ).json()
        resp = client.put(f"/api/v1/notes/{note['id']}", json={"pinned": True})
        assert resp.status_code == 200
        got = resp.json()
        assert got["pinned"] is True
        assert got["title"] == "Title"
        assert len(got["items"]) == 1

    def test_delete_note(self, client: TestClient) -> None:
        note = client.post("/api/v1/notes", json={"title": "Del", "items": []}).json()
        assert client.delete(f"/api/v1/notes/{note['id']}").status_code == 204
        assert client.get(f"/api/v1/notes/{note['id']}").status_code == 404
        assert client.get("/api/v1/notes").json() == []

    def test_delete_404(self, client: TestClient) -> None:
        assert client.delete("/api/v1/notes/nonexistent").status_code == 404

    def test_sync_returns_changes(self, client: TestClient) -> None:
        note = client.post("/api/v1/notes", json={"title": "Sync", "items": []}).json()
        sync = client.get("/api/v1/notes/sync?since=0").json()
        assert len(sync["notes"]) == 1
        assert sync["notes"][0]["id"] == note["id"]
        assert sync["deleted"] == []

    def test_sync_returns_deleted(self, client: TestClient) -> None:
        note = client.post("/api/v1/notes", json={"title": "Del", "items": []}).json()
        client.delete(f"/api/v1/notes/{note['id']}")
        sync = client.get("/api/v1/notes/sync?since=0").json()
        assert sync["notes"] == []
        assert note["id"] in sync["deleted"]

    def test_sync_since_filters(self, client: TestClient) -> None:
        client.post("/api/v1/notes", json={"title": "Old", "items": []})
        future = time.time() + 100
        sync = client.get(f"/api/v1/notes/sync?since={future}").json()
        assert sync["notes"] == []

    def test_suggestions(self, client: TestClient) -> None:
        client.post(
            "/api/v1/notes",
            json={
                "title": "A",
                "items": [{"text": "Bananas", "checked": False}, {"text": "Milk", "checked": True}],
            },
        )
        client.post(
            "/api/v1/notes",
            json={"title": "B", "items": [{"text": "bananas", "checked": False}]},
        )
        sugs = client.get("/api/v1/notes/suggestions").json()
        lower = [s.lower() for s in sugs]
        assert "bananas" in lower
        assert "milk" in lower
        assert lower.count("bananas") == 1

    def test_add_items_one_by_one_via_api(self, client: TestClient) -> None:
        note = client.post("/api/v1/notes", json={"title": "List", "items": []}).json()
        items: list[dict[str, object]] = []
        for text in ["Milk", "Bread", "Eggs", "Butter", "Cheese"]:
            items.append({"text": text, "checked": False})
            resp = client.put(f"/api/v1/notes/{note['id']}", json={"items": items})
            assert resp.status_code == 200
            assert len(resp.json()["items"]) == len(items)
        final = client.get(f"/api/v1/notes/{note['id']}").json()
        assert len(final["items"]) == 5

    def test_anonymous_cannot_access(self, anonymous: TestClient) -> None:
        assert anonymous.get("/api/v1/notes").status_code == 401
        assert anonymous.post("/api/v1/notes", json={"title": "X"}).status_code == 401
