from recallo.scheduler import FULL_SYNC_EVERY, MAX_BACKOFF, Schedule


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
