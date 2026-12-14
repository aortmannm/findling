from datetime import UTC, datetime

import pytest

from findling.index.base import INDEX_SCHEMA
from findling.ingest import pipeline as pipeline_module
from findling.ingest.pipeline import Pipeline
from findling.sdk import Item
from findling.state import StateStore
from tests.support import CountingEmbedder, MemoryIndex

WHEN = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
LONG = "\n\n".join(f"Absatz {i}: Luftdruck der Federgabel und Rebound." * 8 for i in range(6))


def note(text: str = LONG, **overrides: object) -> Item:
    fields: dict[str, object] = {
        "id": "7",
        "kind": "note",
        "title": "Federgabel Einstellungen",
        "text": text,
        "url": "http://notes.example/notes/7",
        "updated": WHEN,
    }
    return Item(**{**fields, **overrides})  # type: ignore[arg-type]


Parts = tuple[Pipeline, MemoryIndex, CountingEmbedder, StateStore]


@pytest.fixture
def parts() -> Parts:
    index, embedder, state = MemoryIndex(), CountingEmbedder(), StateStore(":memory:")
    pipeline = Pipeline(index, embedder, state, chunk_size=500, chunk_overlap=50)
    pipeline.prepare()
    return pipeline, index, embedder, state


def test_indexes_every_chunk_with_its_deep_link(parts: Parts) -> None:
    pipeline, index, _, _ = parts
    assert pipeline.upsert("notes", note())
    chunks = index.items[("notes", "7")]
    assert len(chunks) > 1
    assert {c.url for c in chunks} == {"http://notes.example/notes/7"}
    assert all(len(c.vector) == 8 for c in chunks)


def test_chunks_carry_the_items_date(parts: Parts) -> None:
    pipeline, index, _, _ = parts
    happened = datetime(2024, 5, 1, tzinfo=UTC)
    pipeline.upsert("notes", note(date=happened))
    assert {c.date for c in index.items[("notes", "7")]} == {happened}
    pipeline.upsert("notes", note(id="8"))
    assert {c.date for c in index.items[("notes", "8")]} == {WHEN}, "falls back to updated"


def test_a_new_date_alone_re_indexes_the_item(parts: Parts) -> None:
    pipeline, _, _, _ = parts
    pipeline.upsert("notes", note())
    assert pipeline.upsert("notes", note(date=datetime(2024, 5, 1, tzinfo=UTC)))


def test_an_unchanged_item_is_skipped(parts: Parts) -> None:
    pipeline, _, embedder, _ = parts
    pipeline.upsert("notes", note())
    embedded = len(embedder.embedded)
    assert not pipeline.upsert("notes", note())
    assert len(embedder.embedded) == embedded


def test_an_edit_re_embeds_only_the_changed_chunks(parts: Parts) -> None:
    pipeline, index, embedder, _ = parts
    pipeline.upsert("notes", note())
    total = len(embedder.embedded)
    assert pipeline.upsert("notes", note(LONG + "\n\nNeu: 85 psi."))
    assert 0 < len(embedder.embedded) - total < total
    assert "85 psi" in index.items[("notes", "7")][-1].text


def test_metadata_change_reindexes_without_embedding(parts: Parts) -> None:
    pipeline, index, embedder, _ = parts
    pipeline.upsert("notes", note())
    total = len(embedder.embedded)
    assert pipeline.upsert("notes", note(tags=["bike"]))
    assert len(embedder.embedded) == total
    assert index.items[("notes", "7")][0].tags == ("bike",)


def test_keywords_go_with_every_chunk_and_a_change_needs_no_embedding(parts: Parts) -> None:
    pipeline, index, embedder, _ = parts
    pipeline.upsert("notes", note())
    total = len(embedder.embedded)
    assert pipeline.upsert("notes", note(keywords=["Muster GmbH", "Rechnung"]))
    assert len(embedder.embedded) == total, "keywords are searched, not embedded"
    chunks = index.items[("notes", "7")]
    assert {c.keywords for c in chunks} == {("Muster GmbH", "Rechnung")}


def test_an_item_without_text_is_found_by_its_title(parts: Parts) -> None:
    pipeline, index, _, _ = parts
    pipeline.upsert("notes", note(""))
    assert [c.text for c in index.items[("notes", "7")]] == ["Federgabel Einstellungen"]


def test_delete_removes_the_item(parts: Parts) -> None:
    pipeline, index, _, state = parts
    pipeline.upsert("notes", note())
    pipeline.delete("notes", "7")
    assert index.items == {}
    assert state.item_ids("notes") == set()


def test_a_new_embedder_rebuilds_the_index() -> None:
    index, state = MemoryIndex(), StateStore(":memory:")
    first = Pipeline(index, CountingEmbedder("a"), state)
    first.prepare()
    first.upsert("notes", note())
    state.set_cursor("notes", "2026-03-01")

    second_embedder = CountingEmbedder("b")
    second = Pipeline(index, second_embedder, state)
    second.prepare()
    assert index.resets == 1
    assert state.cursor("notes") is None, "the next sync must be a full one"
    assert second.upsert("notes", note())
    assert second_embedder.embedded, "cached vectors of the old model must not be reused"


def test_a_new_index_schema_rebuilds_the_index(monkeypatch: pytest.MonkeyPatch) -> None:
    index, state = MemoryIndex(), StateStore(":memory:")
    first = Pipeline(index, CountingEmbedder(), state)
    first.prepare()
    first.upsert("notes", note())
    state.set_cursor("notes", "2026-03-01")
    first.prepare()
    assert index.resets == 0, "same schema: nothing to do"

    monkeypatch.setattr(pipeline_module, "INDEX_SCHEMA", INDEX_SCHEMA + 1)
    Pipeline(index, CountingEmbedder(), state).prepare()
    assert index.resets == 1
    assert not index.items
    assert state.cursor("notes") is None, "the next sync must be a full one"


def test_an_index_from_before_schema_versions_counts_as_version_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    index, state = MemoryIndex(), StateStore(":memory:")
    state.set_meta("embedder", CountingEmbedder().id)  # indexed, but no index_schema yet
    monkeypatch.setattr(pipeline_module, "INDEX_SCHEMA", 1)
    Pipeline(index, CountingEmbedder(), state).prepare()
    assert index.resets == 0
    monkeypatch.setattr(pipeline_module, "INDEX_SCHEMA", 2)
    state.set_meta("index_schema", "")  # as if this start were the first with versions
    Pipeline(index, CountingEmbedder(), state).prepare()
    assert index.resets == 1


def test_huge_texts_are_cut_before_embedding() -> None:
    index, embedder = MemoryIndex(), CountingEmbedder()
    pipeline = Pipeline(
        index, embedder, StateStore(":memory:"), chunk_size=500, max_text_chars=2000
    )
    pipeline.prepare()
    pipeline.upsert("notes", note("Zeile mit Text. " * 100_000))
    assert len(embedder.embedded) <= 6, "about 2000 characters, not 1.6 million"


def test_an_item_counts_as_indexed_only_once_the_index_confirmed_it(parts: Parts) -> None:
    pipeline, index, embedder, state = parts
    pipeline.upsert("notes", note())
    assert state.content_hash("notes", "7") is None  # written, not confirmed yet
    assert not pipeline.upsert("notes", note())  # the same version twice is still unchanged
    pipeline.flush()
    restarted = Pipeline(index, embedder, state, chunk_size=500, chunk_overlap=50)
    assert not restarted.upsert("notes", note())


def test_a_failed_index_write_leaves_the_item_to_be_written_again(parts: Parts) -> None:
    pipeline, index, _, state = parts
    pipeline.upsert("notes", note())
    index.fail_next_send = True
    with pytest.raises(RuntimeError):
        pipeline.flush()
    assert state.content_hash("notes", "7") is None
    assert pipeline.upsert("notes", note())


def test_a_removal_is_recorded_once_confirmed(parts: Parts) -> None:
    pipeline, _, _, state = parts
    pipeline.upsert("notes", note())
    pipeline.flush()
    pipeline.delete("notes", "7")
    assert state.item_ids("notes") == {"7"}
    pipeline.flush()
    assert state.item_ids("notes") == set()


def test_confirming_one_source_leaves_the_others_writes_alone(parts: Parts) -> None:
    pipeline, index, _, state = parts
    pipeline.upsert("notes", note())
    pipeline.upsert("mail", note())
    pipeline.flush("mail")
    assert index.calls == ["send mail", "wait mail"]
    assert state.item_ids("mail") == {"7"}
    assert state.item_ids("notes") == set()
