"""Test doubles for the core: an index, an embedder and a connector, all in memory."""

import hashlib
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime

from findling.health import Health
from findling.index.base import IndexChunk, SearchFilters, SearchHit, SearchQuery, SearchResults
from findling.sdk import Bookmark, Checkpoint, Connector, ConnectorConfig, Delete, Item, Reconcile


class MemoryIndex:
    """Keeps chunks in a dict. Search is a plain substring match on title and text."""

    def __init__(self) -> None:
        self.dimensions: int | None = None
        self.items: dict[tuple[str, str], list[IndexChunk]] = {}
        self.resets = 0
        self.sends = 0
        #: "send <source>" and "wait <source>" in the order they happened.
        self.calls: list[str] = []
        self.fail_next_send = False  # waiting for the next send raises, like a failed write

    def setup(self, dimensions: int, *, reset: bool = False) -> None:
        if reset:
            self.items.clear()
            self.resets += 1
        self.dimensions = dimensions

    def replace_item(
        self, source: str, item_id: str, chunks: Sequence[IndexChunk], *, existing: bool = True
    ) -> None:
        if chunks:
            self.items[(source, item_id)] = list(chunks)
        else:
            self.items.pop((source, item_id), None)

    def send(self, source: str) -> Callable[[], None]:
        self.sends += 1
        self.calls.append(f"send {source}")
        failing, self.fail_next_send = self.fail_next_send, False

        def wait() -> None:
            self.calls.append(f"wait {source}")
            if failing:
                raise RuntimeError("index write failed")

        return wait

    def search(self, query: SearchQuery) -> SearchResults:
        q = query.text.lower()
        found = [
            SearchHit(
                c.source,
                c.item_id,
                c.kind,
                c.title,
                c.text,
                c.url,
                c.updated,
                # Raw, unbounded and unsorted on purpose: the API must still answer
                # scores in 0..1 that never rise down the list.
                (c.title + " " + c.text).lower().count(q) * 0.6 if q else None,
                c.text,
                extra=c.extra,
                date=c.date,
                score_details={"matches": (c.title + " " + c.text).lower().count(q)},
            )
            for chunks in self.items.values()
            for c in chunks[:1]
            if q in (c.title + " " + c.text).lower()
            and c.source in query.allowed_sources()
            and _passes(c, query.filters)
        ]
        if query.newest_first:
            found.sort(key=lambda h: h.date.timestamp() if h.date else float("-inf"), reverse=True)
        end = query.offset + query.limit
        return SearchResults(
            hits=found[query.offset : end],
            totals=dict(Counter(h.source for h in found)),
            has_more=len(found) > end,
        )

    def health(self) -> Health:
        return Health.healthy()

    def close(self) -> None:
        pass


def _passes(c: IndexChunk, filters: SearchFilters) -> bool:
    """The items and time range (sources are checked through ``allowed_sources``)."""
    if filters.items is not None and (c.source, c.item_id) not in filters.items:
        return False
    if not filters.has_date_range:
        return True
    if c.date is None:
        return filters.include_undated
    return (filters.date_from is None or c.date >= filters.date_from) and (
        filters.date_to is None or c.date <= filters.date_to
    )


class CountingEmbedder:
    """Deterministic 8-dim vectors derived from a hash; counts every text it embeds."""

    dimensions = 8

    def __init__(self, model: str = "test-model") -> None:
        self.model = model
        self.embedded: list[str] = []

    @property
    def id(self) -> str:
        return f"counting:{self.model}"

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.embedded.extend(texts)
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)

    @staticmethod
    def _vector(text: str) -> list[float]:
        return [b / 255 for b in hashlib.sha256(text.encode()).digest()[:8]]


class ListConnector(Connector[ConnectorConfig]):
    """Serves items from a dict; ``version`` plays the role of a modification counter."""

    name = "list"

    def __init__(self) -> None:
        super().__init__(ConnectorConfig())
        self.rows: dict[str, tuple[int, str]] = {}
        self.deleted: dict[str, int] = {}
        self.version = 0
        self.broken = False
        #: item id -> (date, updated) for items put with dates of their own.
        self.dates: dict[str, tuple[datetime | None, datetime]] = {}
        self.unlinked: set[str] = set()  # ids served without a deep link

    def put(
        self,
        item_id: str,
        title: str,
        *,
        date: datetime | None = None,
        updated: datetime = datetime(2026, 1, 1, tzinfo=UTC),
    ) -> None:
        self.version += 1
        self.rows[item_id] = (self.version, title)
        self.dates[item_id] = (date, updated)

    def remove(self, item_id: str) -> None:
        self.version += 1
        del self.rows[item_id]
        self.deleted[item_id] = self.version

    def full_sync(self) -> Iterator[Item | Checkpoint | Bookmark]:
        if self.broken:
            raise ConnectionError("service unreachable")
        for item_id in self.rows:
            yield self._item(item_id)
        yield Checkpoint(str(self.version))

    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint | Reconcile]:
        since = int(cursor)
        for item_id, (version, _) in self.rows.items():
            if version > since:
                yield self._item(item_id)
        for item_id, version in self.deleted.items():
            if version > since:
                yield Delete(item_id)
        yield Checkpoint(str(self.version))

    def _item(self, item_id: str) -> Item:
        _, title = self.rows[item_id]
        date, updated = self.dates.get(item_id, (None, datetime(2026, 1, 1, tzinfo=UTC)))
        return Item(
            id=item_id,
            kind="note",
            title=title,
            text=f"{title} body",
            url=None if item_id in self.unlinked else f"http://list.example/{item_id}",
            updated=updated,
            date=date,
        )
