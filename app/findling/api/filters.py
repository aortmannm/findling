"""Search filters as the API takes them: sources, a date range, and undated items."""

from collections.abc import Sequence, Set
from datetime import UTC, date, datetime, time

from pydantic import BaseModel, ConfigDict, Field

from findling.api.errors import ApiError, Code
from findling.index.base import SearchFilters

FROM_DESCRIPTION = (
    "Earliest item date, inclusive: `2026-03-01` (start of that day, UTC) or a date "
    "and time with an offset (`2026-03-01T00:00:00+01:00`). An item's date is its own "
    "(a document's date, a mail's Date header), else when it last changed."
)
TO_DESCRIPTION = (
    "Latest item date, inclusive: `2026-03-31` (end of that day, UTC) or a date and "
    "time with an offset."
)
WORKSPACE_DESCRIPTION = (
    "A workspace's id: only its items, and its own job ad and notes. Without a query, "
    "a search lists its items, newest first."
)
UNDATED_DESCRIPTION = (
    "With `from` or `to`: also include items that have no date at all. Without a "
    "range, they are always included."
)


class FiltersOut(BaseModel):
    """The filters a search applied, with the range as absolute times."""

    model_config = ConfigDict(populate_by_name=True)

    sources: list[str]
    date_from: datetime | None = Field(None, alias="from")
    date_to: datetime | None = Field(None, alias="to")
    undated: bool = Field(description="Items without a date are included.")
    workspace: str | None = Field(None, description="Only this workspace's items.")

    @classmethod
    def of(
        cls, filters: SearchFilters, visible: Set[str], workspace: str | None = None
    ) -> "FiltersOut":
        """The filters as applied; only sources the caller may see are named, so the
        echo never confirms that someone else's private source exists."""
        return cls(
            sources=[s for s in filters.sources if s in visible],
            date_from=filters.date_from,
            date_to=filters.date_to,
            undated=filters.include_undated or not filters.has_date_range,
            workspace=workspace,
        )


def search_filters(
    sources: Sequence[str] | None,
    date_from: str | None,
    date_to: str | None,
    undated: bool,
    items: Set[tuple[str, str]] | None = None,
) -> SearchFilters:
    """Validated filters; a bad date or an inverted range is a 400 that says why."""
    start = _bound("from", date_from, end=False)
    stop = _bound("to", date_to, end=True)
    if start and stop and start > stop:
        raise ApiError(
            400, Code.INVALID_REQUEST, f"`from` ({date_from}) is after `to` ({date_to})."
        )
    return SearchFilters(
        sources=tuple(sources or ()),
        date_from=start,
        date_to=stop,
        include_undated=undated,
        items=items,
    )


def _bound(name: str, value: str | None, *, end: bool) -> datetime | None:
    """A date means its whole day in UTC; a date and time needs an offset."""
    if value is None or not value.strip():
        return None
    text = value.strip()
    try:
        if len(text) == 10:
            day = date.fromisoformat(text)
            return datetime.combine(day, time.max if end else time.min, tzinfo=UTC)
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise ApiError(
            400,
            Code.INVALID_REQUEST,
            f"`{name}` must be a date (2026-03-01) or a date and time with an offset "
            f"(2026-03-01T08:00:00+01:00), got {value!r}.",
        ) from None
    if moment.tzinfo is None:
        raise ApiError(
            400,
            Code.INVALID_REQUEST,
            f"`{name}` needs a UTC offset (Z or +01:00) when it has a time, got {value!r}.",
        )
    return moment
