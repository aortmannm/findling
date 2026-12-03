import threading
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import cast

from findling.runtime import Runtime
from findling.scheduler import FULL_SYNC_EVERY, MAX_BACKOFF, Schedule, Scheduler
from findling.state import StateStore
from findling.sync import SyncReport


def test_everything_is_due_at_start_then_after_its_interval() -> None:
    schedule = Schedule({"notes": 60.0, "recipes": 300.0})
    assert schedule.due(0.0) == ["notes", "recipes"]
    schedule.done("notes", ok=True, full=True, now=0.0)
    schedule.done("recipes", ok=True, full=True, now=0.0)
    assert schedule.due(59.0) == []
    assert schedule.due(60.0) == ["notes"]


def test_failures_back_off_exponentially_up_to_an_hour() -> None:
    schedule = Schedule({"notes": 60.0})
    waits = []
    now = 0.0
    for _ in range(8):
        schedule.done("notes", ok=False, full=False, now=now)
        due = schedule.next_due()
        assert due is not None
        waits.append(due - now)
        now = due
    assert waits[:3] == [120.0, 240.0, 480.0]
    assert waits[-1] == MAX_BACKOFF
    schedule.done("notes", ok=True, full=True, now=now)
    assert schedule.next_due() == now + 60.0


def test_a_full_sync_runs_once_a_day() -> None:
    schedule = Schedule({"notes": 60.0})
    assert not schedule.wants_full("notes", 0.0)  # the first sync is full anyway
    schedule.done("notes", ok=True, full=True, now=0.0)
    schedule.done("notes", ok=True, full=False, now=FULL_SYNC_EVERY - 1)
    assert not schedule.wants_full("notes", FULL_SYNC_EVERY - 1)
    assert schedule.wants_full("notes", FULL_SYNC_EVERY)


class _Engine:
    """Stands in for the sync engine: "slow" blocks until released."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.synced: list[str] = []

    def sync(self, source: str, connector: object, *, full: bool = False) -> SyncReport:
        if source == "slow":
            self.release.wait(5)
        self.synced.append(source)
        return SyncReport(source, mode="full")


def _scheduler(
    engine: _Engine, names: list[str], workers: int, offline: object = None
) -> Scheduler:
    runtime = SimpleNamespace(
        offline=offline,
        connectors={n: SimpleNamespace(config=SimpleNamespace(poll_interval=60)) for n in names},
        state=StateStore(":memory:"),
        engine=engine,
        last_reports={},
    )
    return Scheduler(cast(Runtime, runtime), workers=workers)


def _wait_for(check: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def test_a_connector_with_a_complete_change_feed_skips_the_daily_full_sync() -> None:
    schedule = Schedule({"mail": 60.0, "notes": 60.0}, {"mail": None, "notes": 3600.0})
    schedule.done("mail", ok=True, full=True, now=0.0)
    schedule.done("notes", ok=True, full=True, now=0.0)
    assert not schedule.wants_full("mail", 10 * FULL_SYNC_EVERY)
    assert schedule.wants_full("notes", 3600.0)


def test_a_slow_source_does_not_hold_up_the_others() -> None:
    engine = _Engine()
    scheduler = _scheduler(engine, ["slow", "fast"], workers=2)
    scheduler.run_due()
    _wait_for(lambda: engine.synced == ["fast"])
    engine.release.set()
    _wait_for(lambda: sorted(engine.synced) == ["fast", "slow"])


def test_parallel_syncs_stay_within_the_worker_limit_and_never_overlap() -> None:
    engine = _Engine()
    scheduler = _scheduler(engine, ["slow", "a", "b"], workers=1)
    scheduler.run_due()  # only "slow" starts: one worker
    scheduler.run_due()  # still busy: nothing new, and "slow" is not started twice
    time.sleep(0.05)
    assert engine.synced == []
    engine.release.set()
    _wait_for(lambda: engine.synced == ["slow"])
    _wait_for(lambda: scheduler.idle)
    scheduler.run_due()
    _wait_for(lambda: len(engine.synced) == 2)


class _Offline:
    """Stands in for the offline copy: three items wait for their vectors."""

    def __init__(self) -> None:
        self.waiting = 3

    def catch_up(self) -> int:
        done = min(1, self.waiting)
        self.waiting -= done
        return done


def test_the_offline_copy_catches_up_only_while_no_sync_runs() -> None:
    engine = _Engine()
    engine.pipeline = SimpleNamespace(prepare=lambda: None)  # type: ignore[attr-defined]
    offline = _Offline()
    scheduler = _scheduler(engine, ["slow"], workers=1, offline=offline)
    scheduler.start()
    try:
        _wait_for(lambda: not scheduler.idle)
        time.sleep(0.05)
        assert offline.waiting == 3
        engine.release.set()
        _wait_for(lambda: offline.waiting == 0)
    finally:
        scheduler.stop()
