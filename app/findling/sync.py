"""Runs connectors: full sync with reconcile, incremental sync from the stored cursor.

A long full sync that yields bookmarks survives a restart: the next full sync
continues from the last bookmark, and what was yielded before it still counts for
reconcile. A cursor the service no longer accepts leads to a full sync.

A full sync can be throttled (``full_sync_share``): after each item it pauses in
proportion to the time the item took, so a large import uses a fraction of the
CPU. A source's ``max_age_days`` keeps older items out of the index.

Index writes are sent per source in batches of ``flush_every`` items; the index
applies one batch while the next is embedded. A bookmark is stored once everything
before it is confirmed, a cursor only after waiting for every write. A failed batch
stops the sync with an error; nothing unconfirmed counts as done, so the next sync
redoes it.

Errors are contained: one failing item is logged and skipped, one failing connector
is reported and never stops the others.
"""

import logging
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

from findling.ingest.pipeline import Pipeline
from findling.sdk.connector import Connector, CursorExpiredError
from findling.sdk.models import Bookmark, Checkpoint, Delete, Item, Reconcile
from findling.state import StateStore

log = logging.getLogger("findling.sync")

AnyConnector = Connector[Any]


@dataclass
class SyncReport:
    source: str
    mode: str = ""
    indexed: int = 0
    unchanged: int = 0
    deleted: int = 0
    failed_items: int = 0
    error: str | None = None
    seconds: float = 0.0
    finished: datetime | None = None
    failed_ids: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.error is None


RATE_WINDOW = 300.0  # seconds of recent progress the rate is measured over
RATE_MIN_SPAN = 30.0  # no rate or ETA until progress has been watched this long
_SAMPLE_EVERY = 1.0  # seconds between stored samples


@dataclass
class Progress:
    """A sync that is running now. ``total`` is an estimate and may be unknown.

    The rate counts only items finished while this process watched, over the last
    ``RATE_WINDOW`` seconds, so a resumed sync that starts at a high ``done`` count
    shows its real pace and settles quickly when the pace changes.
    """

    source: str
    mode: str
    started: float  # time.monotonic()
    done: int = 0
    total: int | None = None
    _samples: deque[tuple[float, int]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._samples = deque([(self.started, self.done)])

    def resume_from(self, done: int, now: float | None = None) -> None:
        """Start counting at ``done`` items already finished before this run."""
        self.done = done
        self._samples = deque([(_now(now), done)])

    def advance(self, now: float | None = None) -> None:
        """One more item finished."""
        self.done += 1
        at = _now(now)
        if at - self._samples[-1][0] >= _SAMPLE_EVERY:
            self._samples.append((at, self.done))
        while len(self._samples) > 1 and self._samples[1][0] <= at - RATE_WINDOW:
            self._samples.popleft()

    def rate_per_minute(self, now: float | None = None) -> float:
        at = _now(now)
        base_at, base_done = self._samples[0]
        for sample in self._samples:
            if sample[0] > at - RATE_WINDOW:
                break
            base_at, base_done = sample
        elapsed = at - base_at
        if at - self._samples[0][0] < RATE_MIN_SPAN or elapsed <= 0:
            return 0.0
        return (self.done - base_done) / elapsed * 60

    def eta_seconds(self, now: float | None = None) -> float | None:
        rate = self.rate_per_minute(now)
        if self.total is None or rate <= 0:
            return None
        return max(0.0, (self.total - self.done) / rate * 60)


def _now(now: float | None) -> float:
    return time.monotonic() if now is None else now


class SyncEngine:
    def __init__(
        self,
        pipeline: Pipeline,
        state: StateStore,
        *,
        flush_every: int = 1000,
        full_sync_share: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.pipeline = pipeline
        self.state = state
        self.flush_every = flush_every
        #: Pause after each item of a full sync: this many times as long as it took.
        self._pause = 1 / full_sync_share - 1
        self._sleep = sleep
        #: Syncs running right now, by source (for progress in /api/v1/status).
        self.progress: dict[str, Progress] = {}

    def sync(self, source: str, connector: AnyConnector, *, full: bool = False) -> SyncReport:
        """Incremental if a cursor is stored, otherwise (or with ``full``) a full sync."""
        report = SyncReport(source)
        started = time.monotonic()
        cursor = None if full else self.state.cursor(source)
        progress = Progress(source, "full" if cursor is None else "incremental", started)
        self.progress[source] = progress
        try:
            if cursor is not None:
                report.mode = "incremental"
                try:
                    self._incremental(source, connector, cursor, report)
                except CursorExpiredError as exc:
                    log.warning(
                        "cursor expired, running a full sync",
                        extra={"source": source, "error": str(exc)},
                    )
                    self.state.set_cursor(source, None)
                    cursor = None
            if cursor is None:
                report.mode = progress.mode = "full"
                progress.total = self._estimate(source, connector)
                self._full(source, connector, report)
        except Exception as exc:
            log.exception("sync failed", extra={"source": source})
            self._keep_done(source)
            report.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.progress.pop(source, None)
        report.seconds = round(time.monotonic() - started, 3)
        report.finished = datetime.now(UTC)
        log.info("sync finished", extra={"source": source, **_summary(report)})
        return report

    def _keep_done(self, source: str) -> None:
        """After a failed sync, confirm what it wrote, so its bookmarks are stored."""
        try:
            self.pipeline.flush(source)
        except Exception:
            self.pipeline.discard(source)

    def apply(self, source: str, changes: Iterable[Item | Delete], report: SyncReport) -> None:
        """Apply changes from a webhook, and wait until the index has them."""
        for change in changes:
            self._change(source, change, report)
        self.pipeline.flush(source)

    def _change(self, source: str, change: Item | Delete, report: SyncReport) -> None:
        if isinstance(change, Delete):
            self.pipeline.delete(source, change.id)
            report.deleted += 1
        else:
            self._upsert(source, change, report)
        if self.pipeline.unsent(source) >= self.flush_every:
            self.pipeline.send(source)

    def _full(self, source: str, connector: AnyConnector, report: SyncReport) -> None:
        oldest = _oldest(connector)
        seen: set[str] = set()  # since the last bookmark
        cursor: str | None = None
        events = self._full_events(source, connector)
        earlier = self.state.pass_seen(source)
        if (progress := self.progress.get(source)) is not None:
            progress.resume_from(len(earlier))  # a resumed pass shows what is already done
        for event in events:
            if isinstance(event, Checkpoint):
                cursor = event.cursor  # only valid once the whole pass is through
            elif isinstance(event, Bookmark):
                self.pipeline.after_confirmed(
                    source, partial(self.state.set_bookmark, source, event.position, seen)
                )
                earlier |= seen
                seen = set()
            elif oldest is not None and _when(event) < oldest:
                continue  # too old: not seen, so reconcile removes it if indexed
            else:
                seen.add(event.id)
                started = time.monotonic()
                self._change(source, event, report)
                if self._pause > 0:
                    self._sleep((time.monotonic() - started) * self._pause)
        for gone in self.state.item_ids(source) - seen - earlier:
            self._change(source, Delete(gone), report)
        self.pipeline.flush(source)
        self.state.set_cursor(source, cursor)
        self.state.clear_bookmark(source)

    def _full_events(
        self, source: str, connector: AnyConnector
    ) -> Iterable[Item | Checkpoint | Bookmark]:
        """A fresh full sync, or the rest of an interrupted one."""
        position = self.state.bookmark(source)
        if position is not None:
            try:
                events = connector.resume_full_sync(position)
                log.info("resuming full sync", extra={"source": source})
                return events
            except NotImplementedError:
                pass
        self.state.clear_bookmark(source)
        return connector.full_sync()

    def _incremental(
        self, source: str, connector: AnyConnector, cursor: str, report: SyncReport
    ) -> None:
        oldest = _oldest(connector)
        for event in connector.changes(cursor):
            if isinstance(event, Item) and oldest is not None and _when(event) < oldest:
                if self.state.content_hash(source, event.id) is None:
                    continue  # changed, but older than the source keeps
                event = Delete(event.id)  # aged out since it was indexed
            if isinstance(event, Checkpoint):
                self.pipeline.flush(source)
                self.state.set_cursor(source, event.cursor)
            elif isinstance(event, Reconcile):
                self.pipeline.flush(source)  # items added since are in the state now
                for gone in self.state.item_ids(source) - event.ids:
                    self._change(source, Delete(gone), report)
            else:
                self._change(source, event, report)
        self.pipeline.flush(source)

    def _estimate(self, source: str, connector: AnyConnector) -> int | None:
        """How many items a full sync will see: the connector's count, else last time's."""
        try:
            estimate = connector.estimated_total()
        except Exception:
            log.warning("estimate failed", exc_info=True, extra={"source": source})
            estimate = None
        return estimate if estimate is not None else (len(self.state.item_ids(source)) or None)

    def _upsert(self, source: str, item: Item, report: SyncReport) -> None:
        if (progress := self.progress.get(source)) is not None:
            progress.advance()
        try:
            changed = self.pipeline.upsert(source, item)
        except Exception:
            log.exception("item failed", extra={"source": source, "item": item.id})
            report.failed_items += 1
            report.failed_ids.append(item.id)
            return
        if changed:
            report.indexed += 1
        else:
            report.unchanged += 1


def _oldest(connector: AnyConnector) -> datetime | None:
    """Items before this are not indexed (the source's ``max_age_days``)."""
    days = getattr(connector.config, "max_age_days", None)
    return datetime.now(UTC) - timedelta(days=days) if days else None


def _when(item: Item) -> datetime:
    """The item's own date for ``max_age_days``, else when it last changed."""
    return item.date or item.updated


def _summary(report: SyncReport) -> dict[str, object]:
    return {
        "mode": report.mode,
        "indexed": report.indexed,
        "unchanged": report.unchanged,
        "deleted": report.deleted,
        "failed_items": report.failed_items,
        "error": report.error,
        "seconds": report.seconds,
    }
