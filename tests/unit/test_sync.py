from collections.abc import Iterator, Sequence

import pytest

from recallo.ingest.pipeline import Pipeline
from recallo.sdk import Checkpoint, Item
from recallo.state import StateStore
from recallo.sync import Progress, SyncEngine
from tests.support import CountingEmbedder, ListConnector, MemoryIndex


@pytest.fixture
def setup() -> tuple[SyncEngine, MemoryIndex, ListConnector, StateStore]:
    index, state = MemoryIndex(), StateStore(":memory:")
    pipeline = Pipeline(index, CountingEmbedder(), state)
    pipeline.prepare()
    connector = ListConnector()
    connector.put("a", "Packing list")
    connector.put("b", "Einkaufsliste")
    return SyncEngine(pipeline, state), index, connector, state


Setup = tuple[SyncEngine, MemoryIndex, ListConnector, StateStore]


def test_first_sync_is_full_and_stores_the_cursor(setup: Setup) -> None:
    engine, index, connector, state = setup
    report = engine.sync("notes", connector)
    assert (report.mode, report.indexed, report.ok) == ("full", 2, True)
    assert set(index.items) == {("notes", "a"), ("notes", "b")}
    assert state.cursor("notes") == "2"


def test_next_sync_is_incremental(setup: Setup) -> None:
    engine, index, connector, _ = setup
    engine.sync("notes", connector)
    connector.put("c", "Federgabel")
    connector.remove("a")
    report = engine.sync("notes", connector)
    assert (report.mode, report.indexed, report.deleted) == ("incremental", 1, 1)
    assert set(index.items) == {("notes", "b"), ("notes", "c")}


def test_full_sync_removes_items_the_source_no_longer_has(setup: Setup) -> None:
    """Reconcile: catches deletions a service could not report."""
    engine, index, connector, _ = setup
    engine.sync("notes", connector)
    del connector.rows["a"]  # gone without a trace in `deleted`
    report = engine.sync("notes", connector, full=True)
    assert report.deleted == 1
    assert set(index.items) == {("notes", "b")}


class PickyEmbedder(CountingEmbedder):
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if any("Einkaufsliste" in t for t in texts):
            raise ValueError("model rejected the input")
        return super().embed_documents(texts)


def test_one_failing_item_is_skipped_and_counted() -> None:
    state = StateStore(":memory:")
    pipeline = Pipeline(MemoryIndex(), PickyEmbedder(), state)
    pipeline.prepare()
    connector = ListConnector()
    connector.put("a", "Packing list")
    connector.put("b", "Einkaufsliste")
    report = SyncEngine(pipeline, state).sync("notes", connector)
    assert (report.indexed, report.failed_items, report.failed_ids) == (1, 1, ["b"])
    assert report.ok


def test_a_failing_connector_is_reported_not_raised(setup: Setup) -> None:
    engine, _, connector, state = setup
    connector.broken = True
    report = engine.sync("notes", connector)
    assert not report.ok
    assert "service unreachable" in (report.error or "")
    assert state.cursor("notes") is None


def test_progress_is_visible_while_a_sync_runs(setup: Setup) -> None:
    engine, _, connector, _ = setup
    seen: list[tuple[int, int | None]] = []
    original = connector.full_sync

    def watching() -> Iterator[Item | Checkpoint]:
        for event in original():
            if (progress := engine.progress.get("notes")) is not None:
                seen.append((progress.done, progress.total))
            yield event

    connector.full_sync = watching  # type: ignore[method-assign]
    engine.sync("notes", connector)
    assert seen[0] == (0, None), "first sync: total unknown"
    assert seen[-1][0] == 2
    assert "notes" not in engine.progress, "gone when the sync ends"

    connector.full_sync = watching  # type: ignore[method-assign]
    seen.clear()
    engine.sync("notes", connector, full=True)
    assert seen[:1] == [(0, 2)], "later full syncs estimate from last time"


def test_rate_and_eta() -> None:
    progress = Progress("notes", "full", started=100.0, done=30, total=90)
    assert progress.rate_per_minute(now=160.0) == 30.0
    assert progress.eta_seconds(now=160.0) == 120.0
    assert Progress("notes", "full", started=100.0, done=0).eta_seconds(now=160.0) is None
