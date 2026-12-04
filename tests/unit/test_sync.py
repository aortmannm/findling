from collections.abc import Iterator, Sequence

import pytest

from findling.ingest.pipeline import Pipeline
from findling.sdk import Bookmark, Checkpoint, CursorExpiredError, Delete, Item, Reconcile
from findling.state import StateStore
from findling.sync import Progress, SyncEngine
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

    def watching() -> Iterator[Item | Checkpoint | Bookmark]:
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


def _advance(progress: Progress, count: int, start: float, seconds: float) -> None:
    """``count`` items spread evenly over ``seconds`` from ``start``."""
    for i in range(1, count + 1):
        progress.advance(now=start + seconds * i / count)


def test_rate_and_eta() -> None:
    progress = Progress("notes", "full", started=100.0, total=90)
    _advance(progress, 30, start=100.0, seconds=60.0)
    assert progress.rate_per_minute(now=160.0) == 30.0
    assert progress.eta_seconds(now=160.0) == 120.0


def test_no_rate_or_eta_before_enough_samples() -> None:
    progress = Progress("notes", "full", started=100.0, total=90)
    _advance(progress, 5, start=100.0, seconds=10.0)
    assert progress.rate_per_minute(now=110.0) == 0.0
    assert progress.eta_seconds(now=110.0) is None


def test_resumed_sync_counts_only_items_done_since_the_restart() -> None:
    progress = Progress("mail", "full", started=100.0, total=20_000)
    progress.resume_from(15_000, now=100.0)
    _advance(progress, 100, start=100.0, seconds=60.0)
    assert progress.done == 15_100
    assert progress.rate_per_minute(now=160.0) == 100.0
    assert progress.eta_seconds(now=160.0) == 4_900 / 100 * 60


def test_rate_follows_the_recent_pace() -> None:
    progress = Progress("mail", "full", started=0.0, total=100_000)
    _advance(progress, 6_000, start=0.0, seconds=600.0)  # 600/min for ten minutes
    _advance(progress, 600, start=600.0, seconds=600.0)  # then 60/min
    assert progress.rate_per_minute(now=1200.0) == pytest.approx(60.0, rel=0.05)


def test_rate_drops_while_nothing_finishes() -> None:
    progress = Progress("mail", "full", started=0.0, total=1_000)
    _advance(progress, 120, start=0.0, seconds=60.0)
    assert progress.rate_per_minute(now=120.0) == 60.0


class BookmarkingConnector(ListConnector):
    """Yields a bookmark after every item; ``crash_after`` stops the first pass early."""

    def __init__(self) -> None:
        super().__init__()
        self.crash_after: int | None = None
        self.resumed_from: list[str] = []

    def full_sync(self) -> Iterator[Item | Checkpoint | Bookmark]:
        return self._from(0)

    def resume_full_sync(self, position: str) -> Iterator[Item | Checkpoint | Bookmark]:
        self.resumed_from.append(position)
        return self._from(int(position))

    def _from(self, start: int) -> Iterator[Item | Checkpoint | Bookmark]:
        ids = sorted(self.rows)
        for n, item_id in enumerate(ids[start:], start + 1):
            if self.crash_after is not None and n > self.crash_after:
                raise ConnectionError("restart")
            yield self._item(item_id)
            yield Bookmark(str(n))
        yield Checkpoint(str(self.version))


def test_an_interrupted_full_sync_resumes_from_its_last_bookmark() -> None:
    index, state = MemoryIndex(), StateStore(":memory:")
    pipeline = Pipeline(index, CountingEmbedder(), state)
    pipeline.prepare()
    engine = SyncEngine(pipeline, state)
    connector = BookmarkingConnector()
    for item_id in "abc":
        connector.put(item_id, f"Mail {item_id}")
    connector.crash_after = 2
    assert not engine.sync("mail", connector).ok
    assert state.cursor("mail") is None
    connector.crash_after = None
    report = engine.sync("mail", connector)
    assert report.ok
    assert connector.resumed_from == ["2"]
    assert report.indexed == 1, "only the rest is read again"
    assert set(index.items) == {("mail", "a"), ("mail", "b"), ("mail", "c")}, (
        "items from before the restart survive reconcile"
    )
    assert state.cursor("mail") == "3"
    assert state.bookmark("mail") is None


class ReconcilingConnector(ListConnector):
    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint | Reconcile]:
        yield Reconcile(frozenset(self.rows))
        yield Checkpoint(cursor)


def test_resumed_sync_reports_the_items_already_done() -> None:
    index, state = MemoryIndex(), StateStore(":memory:")
    pipeline = Pipeline(index, CountingEmbedder(), state)
    pipeline.prepare()
    engine = SyncEngine(pipeline, state)
    connector = BookmarkingConnector()
    for item_id in "abc":
        connector.put(item_id, f"Mail {item_id}")
    connector.crash_after = 2
    engine.sync("notes", connector, full=True)
    connector.crash_after = None
    seen: list[int] = []
    resumed = connector.resume_full_sync

    def watching(position: str) -> Iterator[Item | Checkpoint | Bookmark]:
        for event in resumed(position):
            seen.append(engine.progress["notes"].done)
            yield event

    connector.resume_full_sync = watching  # type: ignore[method-assign]
    engine.sync("notes", connector, full=True)
    assert seen[0] == 2, "starts at what the first pass finished"


def test_reconcile_in_changes_removes_what_is_gone() -> None:
    index, state = MemoryIndex(), StateStore(":memory:")
    pipeline = Pipeline(index, CountingEmbedder(), state)
    pipeline.prepare()
    engine = SyncEngine(pipeline, state)
    connector = ReconcilingConnector()
    connector.put("a", "Packing list")
    connector.put("b", "Einkaufsliste")
    engine.sync("notes", connector)
    del connector.rows["a"]
    report = engine.sync("notes", connector)
    assert (report.mode, report.deleted) == ("incremental", 1)
    assert set(index.items) == {("notes", "b")}


class ExpiringConnector(ListConnector):
    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint]:
        raise CursorExpiredError("sync token too old")


def test_an_expired_cursor_leads_to_a_full_sync(setup: Setup) -> None:
    engine, _, _, state = setup
    connector = ExpiringConnector()
    connector.put("a", "Packing list")
    engine.sync("notes", connector)
    report = engine.sync("notes", connector)
    assert (report.ok, report.mode) == (True, "full")
    assert state.cursor("notes") == "1"


def test_a_failed_index_write_stops_the_sync_and_the_next_one_redoes_it(setup: Setup) -> None:
    engine, index, connector, state = setup
    index.fail_next_send = True
    report = engine.sync("notes", connector)
    assert not report.ok
    assert state.cursor("notes") is None
    assert state.item_ids("notes") == set()
    report = engine.sync("notes", connector)
    assert (report.mode, report.indexed, report.ok) == ("full", 2, True)
    assert state.item_ids("notes") == {"a", "b"}


def test_index_writes_are_confirmed_in_batches(setup: Setup) -> None:
    engine, index, connector, _ = setup
    for n in range(10):
        connector.put(f"n{n}", f"Notiz {n}")
    engine.flush_every = 4
    engine.sync("notes", connector)
    assert index.calls == [
        "send notes",  # after 4 items: nothing to wait for yet, embedding goes on
        "send notes",  # after 8: the first batch is applied meanwhile
        "wait notes",
        "send notes",  # after 12
        "wait notes",
        "send notes",  # the end: wait for everything before storing the cursor
        "wait notes",
        "wait notes",
    ]


def test_a_bookmark_is_stored_only_once_the_writes_before_it_are_confirmed() -> None:
    index, state = MemoryIndex(), StateStore(":memory:")
    pipeline = Pipeline(index, CountingEmbedder(), state)
    pipeline.prepare()
    stored: list[str | None] = []

    class Watching(BookmarkingConnector):
        def _from(self, start: int) -> Iterator[Item | Checkpoint | Bookmark]:
            for event in super()._from(start):
                stored.append(state.bookmark("mail"))
                yield event

    connector = Watching()
    for item_id in "abcde":
        connector.put(item_id, f"Mail {item_id}")
    engine = SyncEngine(pipeline, state, flush_every=2)
    assert engine.sync("mail", connector).ok
    # Read before each of: a, bookmark 1, b, bookmark 2, c, bookmark 3, d, bookmark 4.
    # Items a-b are sent after b and confirmed once c-d are sent after d: only then
    # are bookmarks 1 and 2 stored.
    assert stored[:8] == [None, None, None, None, None, None, None, "2"]


def test_a_full_sync_pauses_for_its_share_and_updates_never_do(setup: Setup) -> None:
    _, _, connector, state = setup
    pauses: list[float] = []
    pipeline = Pipeline(MemoryIndex(), CountingEmbedder(), state)
    engine = SyncEngine(pipeline, state, full_sync_share=0.25, sleep=pauses.append)
    engine.sync("notes", connector)
    assert len(pauses) == 2  # one per item, three times as long as it took
    connector.put("c", "Federgabel")
    engine.sync("notes", connector)
    assert len(pauses) == 2


def test_a_source_keeps_only_items_from_its_last_days(setup: Setup) -> None:
    engine, index, connector, state = setup
    engine.sync("notes", connector)
    connector.config.max_age_days = 30  # the test items are from January 2026
    report = engine.sync("notes", connector, full=True)
    assert (report.indexed, report.deleted) == (0, 2)
    assert index.items == {}
    connector.put("c", "Federgabel")
    report = engine.sync("notes", connector)
    assert (report.mode, report.indexed, report.deleted) == ("incremental", 0, 0)
    assert state.item_ids("notes") == set()
