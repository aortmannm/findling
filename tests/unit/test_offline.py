import base64
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from seekloft import offline as offline_module
from seekloft.ingest.pipeline import Pipeline
from seekloft.offline import OfflineStore
from seekloft.sdk import Item
from seekloft.state import StateStore
from tests.support import CountingEmbedder, MemoryIndex


def item(item_id: str, title: str, text: str = "Text") -> Item:
    return Item(
        id=item_id,
        kind="note",
        title=title,
        text=text,
        url=f"http://notes.example/{item_id}",
        updated=datetime(2026, 1, 1, tzinfo=UTC),
    )


def setup() -> tuple[Pipeline, OfflineStore, StateStore]:
    state = StateStore(":memory:")
    offline = OfflineStore(state, CountingEmbedder("small"), max_text_chars=10)
    pipeline = Pipeline(MemoryIndex(), CountingEmbedder(), state, offline=offline)
    pipeline.prepare()
    return pipeline, offline, state


def test_indexed_items_land_in_the_bundle_with_a_small_vector() -> None:
    pipeline, offline, _ = setup()
    pipeline.upsert("notes", item("1", "Packliste", "Zelt, Kocher, Stirnlampe"))
    assert (
        offline.bundle(epoch=None, since=0, sources=["notes"], user="1").items == []
    )  # waits for its vector
    assert offline.catch_up() == 1
    bundle = offline.bundle(epoch=None, since=0, sources=["notes"], user="1")
    [doc] = bundle.items
    assert (doc["source"], doc["id"], doc["title"]) == ("notes", "1", "Packliste")
    assert doc["text"] == "Zelt, Koch", "text is cut at max_text_chars"
    assert len(base64.b64decode(doc["vector"])) == 8  # one int8 per dimension
    assert doc["date"] == "2026-01-01T00:00:00+00:00"
    assert bundle.seq > 0
    assert not bundle.more


def test_deltas_carry_only_changes_and_deletions() -> None:
    pipeline, offline, _ = setup()
    pipeline.upsert("notes", item("1", "A"))
    pipeline.upsert("notes", item("2", "B"))
    offline.catch_up()
    first = offline.bundle(epoch=None, since=0, sources=["notes"], user="1")
    pipeline.upsert("notes", item("2", "B edited"))
    pipeline.delete("notes", "1")
    offline.catch_up()
    delta = offline.bundle(epoch=first.epoch, since=first.seq, sources=["notes"], user="1")
    assert [d["title"] for d in delta.items] == ["B edited"]
    assert delta.deleted == [{"source": "notes", "id": "1"}]
    assert (
        offline.bundle(epoch=delta.epoch, since=delta.seq, sources=["notes"], user="1").items == []
    )


def test_pages_and_a_new_epoch_start_over() -> None:
    pipeline, offline, state = setup()
    for n in range(5):
        pipeline.upsert("notes", item(str(n), f"Note {n}"))
    offline.catch_up()
    page = offline.bundle(epoch=None, since=0, limit=2, sources=["notes"], user="1")
    assert len(page.items) == 2
    assert page.more
    assert page.remaining == 3
    rest = offline.bundle(epoch=page.epoch, since=page.seq, limit=10, sources=["notes"], user="1")
    assert len(rest.items) == 3
    assert not rest.more
    assert rest.remaining == 0

    state.reset_index_state()  # e.g. a new embedder: the server rebuilds everything
    pipeline.upsert("notes", item("9", "After reset"))
    offline.catch_up()
    fresh = offline.bundle(epoch=page.epoch, since=rest.seq, sources=["notes"], user="1")
    assert fresh.epoch != page.epoch
    assert [d["title"] for d in fresh.items] == ["After reset"]


def test_switching_the_offline_copy_on_later_fills_it_on_the_next_full_sync() -> None:
    state = StateStore(":memory:")
    pipeline = Pipeline(MemoryIndex(), CountingEmbedder(), state)
    pipeline.prepare()
    pipeline.upsert("notes", item("1", "Old note"))
    pipeline.flush()
    offline = OfflineStore(state, CountingEmbedder("small"))
    pipeline = Pipeline(pipeline.index, pipeline.embedder, state, offline=offline)
    assert not pipeline.upsert("notes", item("1", "Old note"))  # unchanged in the index
    offline.catch_up()
    assert [
        d["title"] for d in offline.bundle(epoch=None, since=0, sources=["notes"], user="1").items
    ] == ["Old note"]


def test_vectors_are_computed_in_batches_after_indexing() -> None:
    pipeline, offline, _ = setup()
    small = offline.embedder
    assert isinstance(small, CountingEmbedder)
    for n in range(5):
        pipeline.upsert("notes", item(str(n), f"Note {n}"))
    assert small.embedded == []  # indexing doesn't run the second model
    assert (offline.catch_up(batch=3), offline.catch_up(batch=3), offline.catch_up()) == (3, 2, 0)
    assert len(small.embedded) == 5
    assert len(offline.bundle(epoch=None, since=0, sources=["notes"], user="1").items) == 5


def test_the_small_model_is_let_go_once_every_item_has_its_vector() -> None:
    state = StateStore(":memory:")
    idle: list[int] = []
    offline = OfflineStore(state, CountingEmbedder("small"), on_idle=lambda: idle.append(1))
    pipeline = Pipeline(MemoryIndex(), CountingEmbedder(), state, offline=offline)
    pipeline.prepare()
    for n in range(3):
        pipeline.upsert("notes", item(str(n), f"Note {n}"))
    offline.catch_up(batch=2)
    assert idle == []  # more waiting: keep the model
    offline.catch_up(batch=2)
    offline.catch_up(batch=2)
    assert idle == [1]


def test_an_item_changed_while_waiting_gets_the_vector_of_its_new_text() -> None:
    pipeline, offline, _ = setup()
    pipeline.upsert("notes", item("1", "Draft"))
    [(_, _, doc)] = offline.state.offline_waiting(10)
    pipeline.upsert("notes", item("1", "Final"))
    offline.state.set_offline_vectors([("notes", "1", doc, b"\x01")])  # a stale result
    offline.catch_up()
    [only] = offline.bundle(epoch=None, since=0, sources=["notes"], user="1").items
    assert only["title"] == "Final"


def test_only_recent_items_go_into_the_copy() -> None:
    state = StateStore(":memory:")
    offline = OfflineStore(
        state,
        CountingEmbedder("small"),
        max_age_days=30,
        clock=lambda: datetime(2026, 1, 20, tzinfo=UTC),
    )
    pipeline = Pipeline(MemoryIndex(), CountingEmbedder(), state, offline=offline)
    pipeline.prepare()
    pipeline.upsert("notes", item("new", "Recent"))
    old = item("old", "Last year")
    pipeline.upsert("notes", replace(old, updated=datetime(2025, 1, 1, tzinfo=UTC)))
    offline.catch_up()
    assert [
        d["title"] for d in offline.bundle(epoch=None, since=0, sources=["notes"], user="1").items
    ] == ["Recent"]


def test_a_new_bundle_format_starts_every_copy_over(monkeypatch: pytest.MonkeyPatch) -> None:
    pipeline, offline, _ = setup()
    pipeline.upsert("notes", item("1", "Old note"))
    offline.catch_up()
    first = offline.bundle(epoch=None, since=0, sources=["notes"], user="1")
    monkeypatch.setattr(offline_module, "FORMAT", offline_module.FORMAT + 1)
    after = offline.bundle(epoch=first.epoch, since=first.seq, sources=["notes"], user="1")
    assert after.epoch != first.epoch
    assert after.format == first.format + 1
    assert [d["title"] for d in after.items] == ["Old note"], "sent again in full"


def test_bundle_holds_only_the_sources_the_user_may_see() -> None:
    pipeline, offline, _ = setup()
    pipeline.upsert("notes", item("1", "Packliste"))
    pipeline.upsert("mail", item("2", "Private mail"))
    offline.catch_up()
    bundle = offline.bundle(epoch=None, since=0, sources=["notes"], user="1")
    assert [d["title"] for d in bundle.items] == ["Packliste"]
    pipeline.delete("mail", "2")
    assert (
        offline.bundle(epoch=bundle.epoch, since=bundle.seq, sources=["notes"], user="1").deleted
        == []
    )
    assert offline.bundle(epoch=None, since=0, sources=[], user="1").items == []


def test_a_change_in_visible_sources_or_user_starts_a_new_copy() -> None:
    _, offline, _ = setup()
    epoch = offline.bundle(epoch=None, since=0, sources=["notes"], user="1").epoch
    assert offline.bundle(epoch=None, since=0, sources=["notes"], user="1").epoch == epoch
    assert offline.bundle(epoch=None, since=0, sources=["notes", "mail"], user="1").epoch != epoch
    assert offline.bundle(epoch=None, since=0, sources=["notes"], user="2").epoch != epoch
