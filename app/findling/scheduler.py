"""Runs every connector on its own interval in the background.

Sources sync in parallel (``ingest.parallel_sources`` at a time), so one long
first sync doesn't hold up the others; one source never runs twice at once.
A connector that fails is retried with exponential backoff (capped at an hour);
the others keep running. Once a day each connector gets a full sync, which also
removes items that were deleted at the source without notice (reconcile); a
connector sets ``full_sync_every`` for another rhythm, or ``None`` when its change
feed reports every deletion.
"""

import logging
import threading
import time
from collections.abc import Callable
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Any

from findling.runtime import Runtime
from findling.sdk.connector import Connector

log = logging.getLogger("findling.scheduler")

MAX_BACKOFF = 3600.0
RELOAD_KEY = "connectors_reload_requested"
FULL_SYNC_EVERY = 24 * 3600.0


@dataclass
class _Slot:
    interval: float
    full_every: float | None = FULL_SYNC_EVERY
    due: float = 0.0
    failures: int = 0
    last_full: float | None = None


class Schedule:
    """When each source is due next. Pure bookkeeping, driven by the caller's clock."""

    def __init__(
        self, intervals: dict[str, float], full_every: dict[str, float | None] | None = None
    ) -> None:
        self._slots = {
            name: _Slot(interval, (full_every or {}).get(name, FULL_SYNC_EVERY))
            for name, interval in intervals.items()
        }

    def due(self, now: float) -> list[str]:
        return [name for name, slot in self._slots.items() if slot.due <= now]

    def wants_full(self, name: str, now: float) -> bool:
        slot = self._slots[name]
        if slot.full_every is None or slot.last_full is None:
            return False
        return now - slot.last_full >= slot.full_every

    def done(self, name: str, *, ok: bool, full: bool, now: float) -> None:
        slot = self._slots[name]
        if ok:
            slot.failures = 0
            slot.due = now + slot.interval
            if full or slot.last_full is None:
                slot.last_full = now
        else:
            slot.failures += 1
            slot.due = now + min(slot.interval * 2**slot.failures, MAX_BACKOFF)

    def sync(
        self, intervals: dict[str, float], full_every: dict[str, float | None] | None = None
    ) -> None:
        """Follow a reload: new sources are due now, removed ones are dropped."""
        for name in list(self._slots):
            if name not in intervals:
                del self._slots[name]
        for name, interval in intervals.items():
            every = (full_every or {}).get(name, FULL_SYNC_EVERY)
            if name in self._slots:
                self._slots[name].interval = interval
                self._slots[name].full_every = every
            else:
                self._slots[name] = _Slot(interval, every)

    @property
    def names(self) -> set[str]:
        return set(self._slots)

    def next_due(self, skip: AbstractSet[str] = frozenset()) -> float | None:
        return min((s.due for n, s in self._slots.items() if n not in skip), default=None)


class Scheduler:
    def __init__(
        self,
        runtime: Runtime,
        clock: Callable[[], float] = time.monotonic,
        *,
        workers: int | None = None,
    ) -> None:
        self._runtime = runtime
        self._clock = clock
        self._workers = workers or runtime.settings.ingest.parallel_sources
        self._stop = threading.Event()
        self._wake = threading.Event()  # a sync finished or stop() was called
        self._lock = threading.Lock()  # guards schedule and _running
        self._running: set[str] = set()
        self._thread = threading.Thread(target=self._run, name="findling-sync", daemon=True)
        self.schedule = Schedule(self._intervals(), self._full_every())
        self._reload_seen = runtime.state.meta(RELOAD_KEY)

    @property
    def idle(self) -> bool:
        """No sync is running."""
        with self._lock:
            return not self._running

    def _intervals(self) -> dict[str, float]:
        return {n: float(c.config.poll_interval) for n, c in self._runtime.connectors.items()}

    def _full_every(self) -> dict[str, float | None]:
        return {
            n: getattr(c, "full_sync_every", FULL_SYNC_EVERY)
            for n, c in self._runtime.connectors.items()
        }

    def check_reload(self) -> None:
        """Reload connectors when `findling connector reload` (or the API) asked for it."""
        requested = self._runtime.state.meta(RELOAD_KEY)
        if requested != self._reload_seen:
            self._reload_seen = requested
            self._runtime.reload_connectors()
            with self._lock:
                self.schedule.sync(self._intervals(), self._full_every())
            log.info("connectors reloaded", extra={"sources": sorted(self._runtime.connectors)})

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Stop starting syncs; running ones end with the process (daemon threads)."""
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout)

    def run_due(self) -> None:
        """Start a sync for each source that is due, up to the worker limit."""
        runtime = self._runtime
        disabled = runtime.state.disabled_sources()
        with self._lock:
            now = self._clock()
            for name in self.schedule.due(now):
                if self._stop.is_set() or len(self._running) >= self._workers:
                    return
                if name in self._running or name in disabled:
                    continue
                connector = runtime.connectors.get(name)
                if connector is None:
                    continue
                full = self.schedule.wants_full(name, now)
                self._running.add(name)
                threading.Thread(
                    target=self._sync,
                    args=(name, connector, full),
                    name=f"findling-sync-{name}",
                    daemon=True,
                ).start()

    def _sync(self, name: str, connector: Connector[Any], full: bool) -> None:
        try:
            report = self._runtime.engine.sync(name, connector, full=full)
            self._runtime.last_reports[name] = report
            with self._lock:
                if name in self.schedule.names:  # not removed by a reload meanwhile
                    self.schedule.done(
                        name, ok=report.ok, full=report.mode == "full", now=self._clock()
                    )
        finally:
            with self._lock:
                self._running.discard(name)
            self._wake.set()

    def _catch_up_offline(self) -> bool:
        """While no sync runs, give one batch of the offline copy its vectors.

        Returns True if there may be more. Syncs come first: the copy catches up
        once the index is current, so a first import embeds each item only once.
        """
        offline = self._runtime.offline
        if offline is None or not self.idle:
            return False
        try:
            return offline.catch_up() > 0
        except Exception:
            log.exception("offline copy: computing vectors failed")
            return False

    def _run(self) -> None:
        try:
            self._runtime.engine.pipeline.prepare()
        except Exception:
            log.exception("index setup failed; no syncs will run until restart")
            return
        while not self._stop.is_set():
            self.check_reload()
            self.run_due()
            if self._catch_up_offline():
                continue  # more waiting: next batch, unless a sync is due first
            skip = self._runtime.state.disabled_sources()
            with self._lock:
                next_due = self.schedule.next_due(skip | self._running)
            wait = 60.0 if next_due is None else max(0.5, next_due - self._clock())
            self._wake.wait(min(wait, 10.0))  # also notices reload requests soon
            self._wake.clear()
