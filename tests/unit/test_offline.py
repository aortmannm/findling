import base64
from datetime import UTC, datetime

import pytest

from findling import offline as offline_module
from findling.ingest.pipeline import Pipeline
from findling.offline import OfflineStore
from findling.sdk import Item
from findling.state import StateStore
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
    bundle = offline.bundle(epoch=None, since=0)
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
    first = offline.bundle(epoch=None, since=0)
    pipeline.upsert("notes", item("2", "B edited"))
    pipeline.delete("notes", "1")
    delta = offline.bundle(epoch=first.epoch, since=first.seq)
    assert [d["title"] for d in delta.items] == ["B edited"]
    assert delta.deleted == [{"source": "notes", "id": "1"}]
    assert offline.bundle(epoch=delta.epoch, since=delta.seq).items == []


def test_pages_and_a_new_epoch_start_over() -> None:
    pipeline, offline, state = setup()
    for n in range(5):
        pipeline.upsert("notes", item(str(n), f"Note {n}"))
    page = offline.bundle(epoch=None, since=0, limit=2)
    assert len(page.items) == 2
    assert page.more
    rest = offline.bundle(epoch=page.epoch, since=page.seq, limit=10)
    assert len(rest.items) == 3
    assert not rest.more

    state.reset_index_state()  # e.g. a new embedder: the server rebuilds everything
    pipeline.upsert("notes", item("9", "After reset"))
    fresh = offline.bundle(epoch=page.epoch, since=rest.seq)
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
    assert [d["title"] for d in offline.bundle(epoch=None, since=0).items] == ["Old note"]


def test_a_new_bundle_format_starts_every_copy_over(monkeypatch: pytest.MonkeyPatch) -> None:
    pipeline, offline, _ = setup()
    pipeline.upsert("notes", item("1", "Old note"))
    first = offline.bundle(epoch=None, since=0)
    monkeypatch.setattr(offline_module, "FORMAT", offline_module.FORMAT + 1)
    after = offline.bundle(epoch=first.epoch, since=first.seq)
    assert after.epoch != first.epoch
    assert after.format == first.format + 1
    assert [d["title"] for d in after.items] == ["Old note"], "sent again in full"
