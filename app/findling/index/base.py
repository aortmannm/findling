"""The index interface. The core talks only to this; backends are plugins."""

from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from findling.health import Health

Scalar = str | int | float | bool

#: Version of what an indexed document holds (the fields of ``IndexChunk`` and how
#: backends store them). Bump it when that changes: at the next start the index is
#: emptied and every source syncs again in full, so no document lacks the new field.
INDEX_SCHEMA = 2  # 2: ``date``
# ``keywords`` needed no bump: a document without it just has none, and an item whose
# connector starts to fill it is rewritten by the next full sync (its hash changes).


@dataclass(frozen=True, slots=True)
class IndexChunk:
    """One embedded piece of an item, as stored in the index."""

    source: str
    item_id: str
    chunk_no: int
    kind: str
    title: str
    text: str
    url: str | None
    updated: datetime
    vector: Sequence[float]
    tags: Sequence[str] = ()
    extra: Mapping[str, Scalar] = field(default_factory=dict)
    #: When the thing happened (``Item.effective_date``); filterable and sortable.
    date: datetime | None = None
    #: ``Item.keywords``: searched right after the title.
    keywords: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class SearchFilters:
    """What a search is narrowed to. Every backend applies these before ranking.

    The date range applies to an item's date (``Item.effective_date``: its own date,
    else when it last changed). Items with no date at all fall outside any range
    unless ``include_undated`` is set; without a range, they are always included.
    """

    sources: Sequence[str] = ()
    #: Earliest date, inclusive; None leaves the range open.
    date_from: datetime | None = None
    #: Latest date, inclusive; None leaves the range open.
    date_to: datetime | None = None
    include_undated: bool = False
    #: Only these items, as ``(source, item_id)`` (a workspace's); None: any item. An
    #: empty set finds nothing.
    items: Set[tuple[str, str]] | None = None

    def __post_init__(self) -> None:
        for bound in (self.date_from, self.date_to):
            if bound is not None and bound.tzinfo is None:
                raise ValueError("date_from and date_to must be timezone-aware")
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from is after date_to")

    @property
    def has_date_range(self) -> bool:
        return self.date_from is not None or self.date_to is not None


@dataclass(frozen=True, slots=True)
class SearchQuery:
    """A search. An empty ``text`` lists every item that passes the filters."""

    text: str
    vector: Sequence[float] | None = None
    limit: int = 20
    #: Skip this many hits (of the list as ranked), for "load more".
    offset: int = 0
    filters: SearchFilters = field(default_factory=SearchFilters)
    #: Order by date, newest first, instead of by relevance (undated items last).
    newest_first: bool = False
    semantic_ratio: float = 0.5
    #: Hits found only by meaning (no keyword matched) must reach this similarity,
    #: and at most ``max_semantic`` of them are returned. Keyword hits always stay.
    min_similarity: float = 0.0
    max_semantic: int = 1000
    #: The sources the caller may see. Required, and every backend must apply it on
    #: top of ``filters.sources``: an empty set finds nothing. This is what keeps one user's
    #: private sources out of another's results (see findling.auth.access).
    visible: frozenset[str] = field(kw_only=True)

    def allowed_sources(self) -> list[str]:
        """``visible``, narrowed to ``filters.sources`` if any were asked for; sorted."""
        if self.filters.sources:
            return sorted(self.visible.intersection(self.filters.sources))
        return sorted(self.visible)


@dataclass(frozen=True, slots=True)
class SearchHit:
    """The best-matching chunk of one item (results are grouped per item)."""

    source: str
    item_id: str
    kind: str
    title: str
    snippet: str
    url: str | None
    updated: datetime
    score: float | None
    text: str = ""  # the matching chunk in full, for answers that quote it
    keyword_match: bool = True  # False: found only by meaning
    extra: Mapping[str, Scalar] = field(default_factory=dict)
    date: datetime | None = None
    #: How the backend arrived at ``score``, in its own terms (for debugging).
    score_details: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class SearchResults:
    """One page of hits, and how many items match in all."""

    hits: list[SearchHit]
    #: Matching items per source over all pages, if the backend can count them.
    totals: Mapping[str, int] | None = None
    #: The totals may still grow: a hit found only by meaning can lie beyond the
    #: hits looked at so far.
    totals_are_lower_bounds: bool = False
    #: Another page follows.
    has_more: bool = False


class Index(Protocol):
    def setup(self, dimensions: int, *, reset: bool = False) -> None:
        """Create the index if needed. ``reset`` drops all content (e.g. a new embedder)."""

    def replace_item(
        self, source: str, item_id: str, chunks: Sequence[IndexChunk], *, existing: bool = True
    ) -> None:
        """Replace every chunk of one item. An empty ``chunks`` removes the item.

        ``existing=False`` promises the item is not in the index yet, so nothing has
        to be removed first; that keeps a first full sync to pure additions.

        A backend may buffer writes and send them in batches; ``send`` makes them
        durable.
        """

    def send(self, source: str) -> Callable[[], None]:
        """Send ``source``'s buffered writes, without waiting for the index to apply them.

        The returned function blocks until the index has applied every write of
        ``source`` up to this call, and raises if any of them failed; the caller then
        treats those items as not indexed, so the next sync writes them again. Writes
        of other sources are never sent or waited for, so one source's large import
        doesn't hold up another's small sync. Returning before the writes are applied
        lets the next batch be embedded meanwhile.
        """

    def search(self, query: SearchQuery) -> SearchResults:
        """The page of hits at ``query.offset``, best first, one hit per item."""

    def health(self) -> Health: ...

    def close(self) -> None: ...
