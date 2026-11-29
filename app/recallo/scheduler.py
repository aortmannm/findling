"""Runs every connector on its own interval in one background thread.

A connector that fails is retried with exponential backoff (capped at an hour);
the others keep running. Once a day each connector gets a full sync, which also
removes items that were deleted at the source without notice (reconcile).
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from recallo.runtime import Runtime

log = logging.getLogger("recallo.scheduler")

MAX_BACKOFF = 3600.0
RELOAD_KEY = "connectors_reload_requested"
FULL_SYNC_EVERY = 24 * 3600.0


@dataclass
class _Slot:
    interval: float
    due: float = 0.0
    failures: int = 0
    last_full: float | None = None


class Schedule:
    """When each source is due next. Pure bookkeeping, driven by the caller's clock."""

    def __init__(self, intervals: dict[str, float]) -> None:
        self._slots = {name: _Slot(interval) for name, interval in intervals.items()}

    def due(self, now: float) -> list[str]:
        return [name for name, slot in self._slots.items() if slot.due <= now]

    def wants_full(self, name: str, now: float) -> bool:
        last = self._slots[name].last_full
        return last is not None and now - last >= FULL_SYNC_EVERY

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

    def sync(self, intervals: dict[str, float]) -> None:
        """Follow a reload: new sources are due now, removed ones are dropped."""
        for name in list(self._slots):
            if name not in intervals:
                del self._slots[name]
        for name, interval in intervals.items():
            if name in self._slots:
                self._slots[name].interval = interval
            else:
                self._slots[name] = _Slot(interval)

    def next_due(self) -> float | None:
        return min((s.due for s in self._slots.values()), default=None)


class Scheduler:
    def __init__(self, runtime: Runtime, clock: Callable[[], float] = time.monotonic) -> None:
        self._runtime = runtime
        self._clock = clock
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="recallo-sync", daemon=True)
        self.schedule = Schedule(self._intervals())
        self._reload_seen = runtime.state.meta(RELOAD_KEY)

    def _intervals(self) -> dict[str, float]:
        return {n: float(c.config.poll_interval) for n, c in self._runtime.connectors.items()}

    def check_reload(self) -> None:
        """Reload connectors when `recallo connector reload` (or the API) asked for it."""
        requested = self._runtime.state.meta(RELOAD_KEY)
        if requested != self._reload_seen:
            self._reload_seen = requested
            self._runtime.reload_connectors()
            self.schedule.sync(self._intervals())
            log.info("connectors reloaded", extra={"sources": sorted(self._runtime.connectors)})

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        self._thread.join(timeout)

    def run_due(self) -> None:
        """Sync every source that is due now (one pass)."""
        runtime = self._runtime
        disabled = runtime.state.disabled_sources()
        for name in self.schedule.due(self._clock()):
            if self._stop.is_set():
                return
            if name in disabled or name not in runtime.connectors:
                continue
            full = self.schedule.wants_full(name, self._clock())
            report = runtime.engine.sync(name, runtime.connectors[name], full=full)
            runtime.last_reports[name] = report
            self.schedule.done(name, ok=report.ok, full=report.mode == "full", now=self._clock())

    def _run(self) -> None:
        try:
            self._runtime.engine.pipeline.prepare()
        except Exception:
            log.exception("index setup failed; no syncs will run until restart")
            return
        while not self._stop.is_set():
            self.check_reload()
            self.run_due()
            next_due = self.schedule.next_due()
            wait = 60.0 if next_due is None else max(0.5, next_due - self._clock())
            self._stop.wait(min(wait, 10.0))  # also notices reload requests soon
