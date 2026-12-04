"""How the Meilisearch backend batches, confirms and retries writes (no server needed)."""

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from findling.index.base import IndexChunk
from findling.index.meilisearch import MeilisearchError, MeilisearchIndex, item_key


class FakeMeili:
    """Answers writes with task ids and task lookups with a status; records each write."""

    def __init__(self) -> None:
        self.writes: list[tuple[str, Any]] = []
        self.failing_tasks: set[int] = set()
        self.unavailable = 0  # answer this many requests with 503 first
        self.lookups: list[int] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.unavailable:
            self.unavailable -= 1
            return httpx.Response(503)
        path = request.url.path
        if request.method == "GET" and path.startswith("/tasks/"):
            uid = int(path.rsplit("/", 1)[1])
            self.lookups.append(uid)
            status = "failed" if uid in self.failing_tasks else "succeeded"
            return httpx.Response(200, json={"uid": uid, "status": status, "error": "bad"})
        self.writes.append((path.rsplit("/", 1)[1], json.loads(request.content)))
        return httpx.Response(202, json={"taskUid": len(self.writes)})


def make(fake: FakeMeili, **options: Any) -> MeilisearchIndex:
    config = MeilisearchIndex.Config(url="http://meili.example", index_name="t", **options)
    return MeilisearchIndex(config, transport=httpx.MockTransport(fake))


def chunks(item_id: str, count: int, source: str = "notes") -> list[IndexChunk]:
    return [
        IndexChunk(
            source=source,
            item_id=item_id,
            chunk_no=n,
            kind="note",
            title="Zelt",
            text=f"Teil {n}",
            url=f"http://notes.example/{item_id}",
            updated=datetime(2026, 1, 1, tzinfo=UTC),
            vector=[1.0, 0.0],
        )
        for n in range(count)
    ]


def test_new_items_go_out_as_one_batch_on_flush() -> None:
    fake = FakeMeili()
    index = make(fake)
    for n in range(50):
        index.replace_item("notes", str(n), chunks(str(n), 2), existing=False)
    assert fake.writes == []
    index.flush()
    assert [(kind, len(body)) for kind, body in fake.writes] == [("documents", 100)]
    assert fake.lookups == [1]


def test_a_full_batch_is_sent_without_waiting_for_flush() -> None:
    fake = FakeMeili()
    index = make(fake, batch_documents=4)
    for n in range(5):
        index.replace_item("notes", str(n), chunks(str(n), 1), existing=False)
    assert [len(body) for _, body in fake.writes] == [4]


def test_surplus_chunks_of_changed_items_are_cut_in_one_delete() -> None:
    fake = FakeMeili()
    index = make(fake)
    index.replace_item("notes", "a", chunks("a", 2))
    index.replace_item("notes", "b", chunks("b", 2))
    index.replace_item("notes", "gone", [])
    index.flush()
    a, b, gone = (item_key("notes", i) for i in ("a", "b", "gone"))
    assert fake.writes[1] == (
        "delete",
        {
            "filter": f'(item_key IN ["{gone}"] AND chunk_no >= 0) OR '
            f'(item_key IN ["{a}", "{b}"] AND chunk_no >= 2)'
        },
    )


def test_an_item_written_twice_starts_a_new_batch_so_order_holds() -> None:
    fake = FakeMeili()
    index = make(fake)
    index.replace_item("notes", "a", chunks("a", 3))
    index.replace_item("notes", "a", chunks("a", 1))
    index.flush()
    assert [kind for kind, _ in fake.writes] == ["documents", "delete", "documents", "delete"]
    assert fake.writes[3][1]["filter"].endswith("chunk_no >= 1)")


def test_a_failed_task_fails_the_flush() -> None:
    fake = FakeMeili()
    fake.failing_tasks = {1}
    index = make(fake)
    index.replace_item("notes", "a", chunks("a", 1), existing=False)
    with pytest.raises(MeilisearchError, match="failed"):
        index.flush()
    index.flush()  # the error is reported once; the next set of writes starts clean


def test_queued_tasks_are_bounded() -> None:
    fake = FakeMeili()
    index = make(fake, batch_documents=1, max_queued_tasks=2)
    for n in range(5):
        index.replace_item("notes", str(n), chunks(str(n), 1), existing=False)
    assert fake.lookups == [1, 2, 3]  # waited for the oldest beyond two queued


def test_a_server_error_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("time.sleep", lambda _: None)
    fake = FakeMeili()
    fake.unavailable = 2
    index = make(fake)
    index.replace_item("notes", "a", chunks("a", 1), existing=False)
    index.flush()
    assert len(fake.writes) == 1


def test_a_source_sends_and_waits_only_for_its_own_writes() -> None:
    fake = FakeMeili()
    index = make(fake)
    for n in range(30):
        index.replace_item("mail", str(n), chunks(str(n), 1, "mail"), existing=False)
    index.replace_item("notes", "a", chunks("a", 1), existing=False)
    index.send("notes")()
    assert [(kind, len(body)) for kind, body in fake.writes] == [("documents", 1)]
    assert fake.lookups == [1]
    index.send("notes")()  # nothing new: no request at all
    assert len(fake.writes) == 1
    index.send("mail")()
    assert [len(body) for _, body in fake.writes] == [1, 30]


def test_sending_returns_before_the_writes_are_applied() -> None:
    fake = FakeMeili()
    index = make(fake)
    index.replace_item("mail", "a", chunks("a", 1, "mail"), existing=False)
    wait = index.send("mail")
    assert len(fake.writes) == 1
    assert fake.lookups == []
    wait()
    assert fake.lookups == [1]


def test_a_failed_write_fails_only_its_own_source() -> None:
    fake = FakeMeili()
    fake.failing_tasks = {1}
    index = make(fake)
    index.replace_item("mail", "a", chunks("a", 1, "mail"), existing=False)
    mail = index.send("mail")
    index.replace_item("notes", "b", chunks("b", 1), existing=False)
    index.send("notes")()
    with pytest.raises(MeilisearchError, match="failed"):
        mail()
