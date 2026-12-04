from datetime import UTC, datetime, timedelta, timezone

import pytest

from findling.api.errors import ApiError
from findling.api.filters import search_filters
from findling.index.base import SearchFilters
from findling.index.meilisearch import filter_expression

JAN = datetime(2026, 1, 1, tzinfo=UTC)
FEB = datetime(2026, 2, 1, tzinfo=UTC)


def test_a_date_covers_its_whole_day_and_a_time_keeps_its_offset() -> None:
    whole_day = search_filters(None, "2026-03-01", "2026-03-31", False)
    assert whole_day.date_from == datetime(2026, 3, 1, tzinfo=UTC)
    assert whole_day.date_to is not None
    assert whole_day.date_to.date().isoformat() == "2026-03-31"
    assert whole_day.date_to - datetime(2026, 3, 31, 23, 59, 59, tzinfo=UTC) < timedelta(seconds=1)
    local = search_filters(None, "2026-03-01T00:00:00+01:00", None, False)
    assert local.date_from == datetime(2026, 3, 1, tzinfo=timezone(timedelta(hours=1)))
    assert local.date_to is None


@pytest.mark.parametrize(
    ("date_from", "date_to", "message"),
    [
        ("March", None, "must be a date"),
        ("2026-03-01T08:00:00", None, "needs a UTC offset"),
        ("2026-04-01", "2026-03-01", "is after"),
    ],
)
def test_bad_ranges_are_refused_with_a_reason(
    date_from: str, date_to: str | None, message: str
) -> None:
    with pytest.raises(ApiError, match=message) as error:
        search_filters(None, date_from, date_to, False)
    assert error.value.status == 400


def test_without_a_range_only_the_sources_are_filtered() -> None:
    assert filter_expression(["notes"], SearchFilters()) == 'source IN ["notes"]'
    assert filter_expression(["notes"], SearchFilters(include_undated=True)) == (
        'source IN ["notes"]'
    )


def test_sources_and_an_open_ended_range() -> None:
    where = filter_expression(["mail", "notes"], SearchFilters(date_from=JAN))
    assert where == f'source IN ["mail", "notes"] AND (date >= {int(JAN.timestamp())})'


def test_undated_items_join_the_range_only_when_asked() -> None:
    closed = SearchFilters(date_from=JAN, date_to=FEB)
    span = f"date >= {int(JAN.timestamp())} AND date <= {int(FEB.timestamp())}"
    assert filter_expression(["notes"], closed) == f'source IN ["notes"] AND ({span})'
    with_undated = SearchFilters(date_from=JAN, date_to=FEB, include_undated=True)
    assert filter_expression(["notes"], with_undated) == (
        f'source IN ["notes"] AND (({span}) OR date IS NULL OR date NOT EXISTS)'
    )
