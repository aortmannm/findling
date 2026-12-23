"""Meilisearch backend: hybrid keyword + vector search with vectors supplied by Findling."""

import contextlib
import functools
import hashlib
import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from findling.errors import FindlingError
from findling.health import Health
from findling.index.base import IndexChunk, SearchFilters, SearchHit, SearchQuery, SearchResults
from findling.index.scoring import final_scores, lowest_score
from findling.index.ties import spread_ties

EMBEDDER = "default"
DEFAULT_INDEX = "findling"
LEGACY_INDEX = "recallo"  # the default before the rename; kept so no re-index is needed
#: Meilisearch returns at most this many hits of one search (its ``maxTotalHits``).
MAX_HITS = 1000
#: Words a keyword search treats as the same, by default (German and English; the
#: vector side bridges other languages and phrasings). Tuned with bench/eval_search.py.
DEFAULT_SYNONYMS: tuple[tuple[str, ...], ...] = (
    ("rechnung", "invoice", "bill", "quittung", "receipt", "beleg", "kassenbon"),
)

log = logging.getLogger("findling.index.meilisearch")


class MeilisearchError(FindlingError):
    pass


_JSON = {"Content-Type": "application/json"}


def filter_expression(sources: Sequence[str], filters: SearchFilters) -> str:
    """The Meilisearch ``filter``: only ``sources`` (the ones the caller may see and
    asked for), and ``filters``' time range and items.

    ``date`` is stored as Unix seconds, or null for an item without a date.
    """
    parts = [f"source IN {json.dumps(list(sources))}"]
    if filters.has_date_range:
        bounds = []
        if filters.date_from is not None:
            bounds.append(f"date >= {int(filters.date_from.timestamp())}")
        if filters.date_to is not None:
            bounds.append(f"date <= {int(filters.date_to.timestamp())}")
        in_range = " AND ".join(bounds)
        if filters.include_undated:
            in_range = f"({in_range}) OR date IS NULL OR date NOT EXISTS"
        parts.append(f"({in_range})")
    if filters.items is not None:
        keys = sorted(item_key(source, item_id) for source, item_id in filters.items)
        parts.append(f"item_key IN {json.dumps(keys)}")
    return " AND ".join(parts)


def synonym_map(groups: Sequence[Sequence[str]]) -> dict[str, list[str]]:
    """Meilisearch ``synonyms`` for groups of equivalent words: each word maps to every
    other word of its groups (lowercased, deduplicated)."""
    result: dict[str, list[str]] = {}
    for group in groups:
        words = list(dict.fromkeys(w.strip().lower() for w in group if w.strip()))
        for word in words:
            others = result.setdefault(word, [])
            others += [w for w in words if w != word and w not in others]
    return {word: others for word, others in result.items() if others}


def item_key(source: str, item_id: str) -> str:
    """A filter-safe key for one item (Meilisearch ids allow only ``[A-Za-z0-9_-]``)."""
    return hashlib.sha256(f"{source}\0{item_id}".encode()).hexdigest()[:40]


class MeilisearchIndex:
    class Config(BaseModel):
        model_config = ConfigDict(extra="forbid")

        url: str = "http://localhost:7700"
        api_key: SecretStr | None = None
        index_name: str | None = Field(
            None,
            description='The Meilisearch index to use. Default: "findling", or "recallo" '
            "if only that one exists (an installation from before the rename).",
        )
        timeout: float = 30.0
        task_timeout: float = 600.0
        batch_documents: int = Field(
            1000, ge=1, description="Chunks sent in one request while syncing."
        )
        batch_bytes: int = Field(
            8_000_000, ge=1, description="A batch is sent once its JSON reaches this size."
        )
        max_queued_tasks: int = Field(
            4,
            ge=1,
            description="Writes queued in Meilisearch at most; syncing waits for the oldest "
            "beyond that, so a slow index slows the sync instead of piling up work.",
        )
        retries: int = Field(
            3, ge=0, description="Retries of a request that failed to connect or got a 5xx."
        )
        synonyms: list[list[str]] = Field(
            default_factory=lambda: [list(g) for g in DEFAULT_SYNONYMS],
            description="Groups of words a keyword search treats as the same (each finds "
            "the others). Replaces the default groups; [] turns synonyms off.",
        )

    def __init__(self, config: Config, *, transport: httpx.BaseTransport | None = None) -> None:
        self.config = config
        headers = (
            {"Authorization": f"Bearer {config.api_key.get_secret_value()}"}
            if config.api_key
            else {}
        )
        self._http = httpx.Client(
            base_url=config.url, headers=headers, timeout=config.timeout, transport=transport
        )
        #: Each source's writes not confirmed yet. Sources sync in parallel threads and
        #: never send or wait for each other's writes.
        self._sources: dict[str, _SourceWrites] = {}
        self._sources_lock = threading.Lock()
        #: Tasks sent and not known to be done, of every source (bounded by
        #: ``max_queued_tasks``).
        self._queued: deque[int] = deque()
        self._queued_lock = threading.Lock()

    @functools.cached_property
    def _uid(self) -> str:
        if self.config.index_name:
            return self.config.index_name
        if self._exists(LEGACY_INDEX) and not self._exists(DEFAULT_INDEX):
            log.warning(
                "Using the index %r from before the rename. To move to a new one, set "
                "[index] index_name = %r and run `findling sync --reindex`.",
                LEGACY_INDEX,
                DEFAULT_INDEX,
            )
            return LEGACY_INDEX
        return DEFAULT_INDEX

    def _exists(self, uid: str) -> bool:
        return self._http.get(f"/indexes/{uid}").status_code == 200

    # -- setup ---------------------------------------------------------------------------

    def setup(self, dimensions: int, *, reset: bool = False) -> None:
        exists = self._exists(self._uid)
        if exists and reset:
            self._wait(self._call("DELETE", f"/indexes/{self._uid}"))
            exists = False
        if not exists:
            self._wait(self._call("POST", "/indexes", json={"uid": self._uid, "primaryKey": "id"}))
        else:
            current = self._call("GET", f"/indexes/{self._uid}/settings/embedders").get(EMBEDDER)
            if current and current.get("dimensions") != dimensions:
                raise MeilisearchError(
                    f"Index {self._uid!r} holds {current.get('dimensions')}-dim vectors, but the "
                    f"embedder produces {dimensions}. Rebuild it with `findling sync --reindex`."
                )
        settings = {
            # In order of importance (Meilisearch's attributeRank rule).
            "searchableAttributes": ["title", "keywords", "tags", "text"],
            "filterableAttributes": [
                "source",
                "kind",
                "tags",
                "updated",
                "date",
                "item_key",
                "chunk_no",
            ],
            "sortableAttributes": ["updated", "date"],
            "distinctAttribute": "item_key",
            "embedders": {EMBEDDER: {"source": "userProvided", "dimensions": dimensions}},
            "synonyms": synonym_map(self.config.synonyms),
        }
        self._wait(self._call("PATCH", f"/indexes/{self._uid}/settings", json=settings))

    # -- writes --------------------------------------------------------------------------

    def replace_item(
        self, source: str, item_id: str, chunks: Sequence[IndexChunk], *, existing: bool = True
    ) -> None:
        key = item_key(source, item_id)
        # Writes are buffered per source and sent in batches: one task adds the chunks
        # of every item in the batch (overwriting chunks 0..n-1 in place), one more
        # deletes the surplus chunks of items that were longer before. Within a batch
        # the two never touch the same document, as each item is in a batch at most once.
        writes = self._writes_of(source)
        with writes.lock:
            if key in writes.batched:
                self._post(writes)
            writes.batched.add(key)
            for c in chunks:
                document = json.dumps(self._document(key, c))
                writes.buffer.append(document)
                writes.buffer_bytes += len(document)
            if existing:
                writes.surplus.setdefault(len(chunks), []).append(key)
            if (
                len(writes.batched) >= self.config.batch_documents
                or len(writes.buffer) >= self.config.batch_documents
                or writes.buffer_bytes >= self.config.batch_bytes
            ):
                self._post(writes)

    def send(self, source: str) -> Callable[[], None]:
        """Send ``source``'s buffered writes; the returned function waits for them."""
        writes = self._writes_of(source)
        with writes.lock:
            self._post(writes)
            tasks, writes.tasks = writes.tasks, []
            error, writes.error = writes.error, None

        def wait() -> None:
            failure = error
            for uid in tasks:
                try:
                    if failure is None:
                        self._wait({"taskUid": uid})
                except (httpx.HTTPError, MeilisearchError) as exc:
                    failure = exc
                finally:
                    self._done(uid)
            if failure is not None:
                raise MeilisearchError(f"Writing to the index failed: {failure}") from failure

        return wait

    def flush(self) -> None:
        """Send every source's writes and wait for all of them (for tests and CLI runs)."""
        with self._sources_lock:
            sources = list(self._sources)
        waits = [self.send(source) for source in sources]
        failure: MeilisearchError | None = None
        for wait in waits:
            try:
                wait()
            except MeilisearchError as exc:
                failure = failure or exc
        if failure is not None:
            raise failure

    def _writes_of(self, source: str) -> "_SourceWrites":
        with self._sources_lock:
            return self._sources.setdefault(source, _SourceWrites())

    def _post(self, writes: "_SourceWrites") -> None:
        """Send the buffer as tasks (the caller holds ``writes.lock``)."""
        documents, surplus = writes.buffer, writes.surplus
        writes.buffer, writes.buffer_bytes, writes.surplus, writes.batched = [], 0, {}, set()
        if documents:
            body = f"[{','.join(documents)}]".encode()
            self._enqueue(writes, f"/indexes/{self._uid}/documents", body)
        if surplus:
            where = " OR ".join(
                f"(item_key IN {json.dumps(keys)} AND chunk_no >= {n})"
                for n, keys in sorted(surplus.items())
            )
            body = json.dumps({"filter": where}).encode()
            self._enqueue(writes, f"/indexes/{self._uid}/documents/delete", body)

    def _enqueue(self, writes: "_SourceWrites", path: str, body: bytes) -> None:
        """Queue a write task; beyond ``max_queued_tasks``, wait for the oldest first.

        A failure is kept for ``send`` to report, so one bad batch fails the whole
        set of the source's writes since the last send, never silently.
        """
        if writes.error is not None:
            return  # this set of writes is lost anyway; send reports why
        try:
            uid = self._call("POST", path, content=body, headers=_JSON)["taskUid"]
        except (httpx.HTTPError, MeilisearchError) as exc:
            writes.error = exc
            return
        writes.tasks.append(uid)
        with self._queued_lock:
            self._queued.append(uid)
        while True:
            with self._queued_lock:
                if len(self._queued) <= self.config.max_queued_tasks:
                    return
                oldest = self._queued[0]
            with contextlib.suppress(httpx.HTTPError, MeilisearchError):
                self._settle(oldest)  # success or failure is its own source's to report
            self._done(oldest)

    def _done(self, uid: int) -> None:
        with self._queued_lock:
            if uid in self._queued:
                self._queued.remove(uid)

    @staticmethod
    def _document(key: str, c: IndexChunk) -> dict[str, Any]:
        return {
            "id": f"{key}-{c.chunk_no}",
            "item_key": key,
            "source": c.source,
            "item_id": c.item_id,
            "chunk_no": c.chunk_no,
            "kind": c.kind,
            "title": c.title,
            "text": c.text,
            "url": c.url,
            "updated": int(c.updated.timestamp()),
            "date": int(c.date.timestamp()) if c.date else None,
            "tags": list(c.tags),
            "keywords": list(c.keywords),
            "extra": dict(c.extra),
            "_vectors": {EMBEDDER: list(c.vector)},
        }

    # -- reads ---------------------------------------------------------------------------

    def search(self, query: SearchQuery) -> SearchResults:
        """Hits in a stable order: the first page of the hybrid ranking, then every
        other keyword match in keyword order.

        Meilisearch's hybrid ranking can't be paged through: deep down it is all
        meaning, and it leaves out keyword matches (in one test 23 of 26). Hits
        found only by meaning are capped and filtered after ranking, so they only
        come on the first page. Pages after it are keyword matches that the first
        page doesn't hold. Every page must use the same ``limit``.
        """
        allowed = query.allowed_sources()
        nothing_chosen = query.filters.items is not None and not query.filters.items
        if not allowed or nothing_chosen:
            return SearchResults(hits=[], totals={})
        body = self._search_body(query)
        count = {
            **self._keyword_body(query),
            # Keyword matches per source, per item: a hybrid query's facets count its
            # meaning candidates too, and only exhaustive paging (``page``) counts
            # per item (distinct) exactly.
            "page": 1,
            "hitsPerPage": 0,
            "facets": ["source"],
        }
        first_raw, counted = self._call(
            "POST", "/multi-search", json={"queries": [{**body, "limit": query.limit}, count]}
        )["results"]
        first = self._ordered(self._read_hits(first_raw["hits"], query), query)
        if query.vector is not None and query.semantic_ratio >= 1:
            # Everything matches by meaning: no keyword list, no totals.
            return SearchResults(hits=first if query.offset == 0 else [])
        totals: dict[str, int] = dict(counted.get("facetDistribution", {}).get("source", {}))
        meaning_only = [h for h in first if not h.keyword_match]
        for hit in meaning_only:
            totals[hit.source] = totals.get(hit.source, 0) + 1
        listed = min(sum(totals.values()), MAX_HITS)
        end = query.offset + query.limit
        if query.offset == 0:
            return SearchResults(hits=first, totals=totals, has_more=listed > end)
        hits = self._ordered(
            self._keyword_page(query, exclude=first, offset=query.offset - len(first)), query
        )
        # Scored by another query: none may show more than the first page's last hit.
        hits = final_scores(hits, ranked=not query.newest_first, ceiling=lowest_score(first))
        # A short keyword page is the last one, even if the count (taken while a
        # sync writes) promised more.
        more = listed > end and len(hits) == query.limit
        return SearchResults(hits=hits, totals=totals, has_more=more)

    @staticmethod
    def _ordered(hits: list[SearchHit], query: SearchQuery) -> list[SearchHit]:
        """Hits of equal score in a deliberate order (see ``spread_ties``)."""
        return hits if query.newest_first else spread_ties(hits)

    def _keyword_page(
        self, query: SearchQuery, *, exclude: Sequence[SearchHit], offset: int
    ) -> list[SearchHit]:
        """Keyword matches after the first page, leaving out what it showed."""
        keyword_only = replace(query, vector=None)
        body = self._search_body(keyword_only)
        del body["indexUid"]
        if exclude:
            shown = [item_key(h.source, h.item_id) for h in exclude]
            body["filter"] = f"({body['filter']}) AND item_key NOT IN {json.dumps(shown)}"
        body |= {"offset": max(offset, 0), "limit": query.limit}
        result = self._call("POST", f"/indexes/{self._uid}/search", json=body)
        return self._read_hits(result["hits"], keyword_only)

    def _keyword_body(self, query: SearchQuery) -> dict[str, Any]:
        body: dict[str, Any] = {
            "indexUid": self._uid,
            "q": query.text,
            # Drop the most common words first when not all match ("Wie hoch ist die
            # Kaltmiete" keeps "Kaltmiete"); the default drops the last word first.
            "matchingStrategy": "frequency",
        }
        # Only the sources the caller may see (applies to keyword and vector hits
        # alike), and the time range.
        body["filter"] = filter_expression(query.allowed_sources(), query.filters)
        if query.newest_first:
            body["sort"] = ["date:desc"]
        return body

    def _search_body(self, query: SearchQuery) -> dict[str, Any]:
        body = self._keyword_body(query) | {
            "attributesToRetrieve": [
                "source",
                "item_id",
                "kind",
                "title",
                "url",
                "updated",
                "date",
                "text",
                "extra",
            ],
            "attributesToCrop": ["text"],
            "cropLength": 40,
            "attributesToHighlight": ["text"],
            "highlightPreTag": "<mark>",
            "highlightPostTag": "</mark>",
            "showRankingScore": True,
            # A hit with no matched word was found only by meaning. (The ranking
            # details can't tell: a hit found both ways may carry the vector score.)
            "showMatchesPosition": True,
            "showRankingScoreDetails": True,  # the similarity of meaning-only hits
        }
        if query.vector is not None:
            body["vector"] = list(query.vector)
            body["hybrid"] = {"embedder": EMBEDDER, "semanticRatio": query.semantic_ratio}
        return body

    @staticmethod
    def _read_hits(raw: list[dict[str, Any]], query: SearchQuery) -> list[SearchHit]:
        """The hits that count: keyword hits, and the closest meaning-only ones."""
        hits: list[SearchHit] = []
        semantic = 0
        for h in raw:
            # Without a query nothing matches a word, but every hit was asked for.
            keyword = not query.text.strip() or bool(h.get("_matchesPosition"))
            if not keyword:
                vector = h.get("_rankingScoreDetails", {}).get("vectorSort", {})
                similarity = vector.get("similarity", h.get("_rankingScore", 0.0))
                if similarity < query.min_similarity or semantic >= query.max_semantic:
                    continue
                semantic += 1
            hits.append(
                SearchHit(
                    source=h["source"],
                    item_id=h["item_id"],
                    kind=h["kind"],
                    title=h["title"],
                    snippet=h.get("_formatted", {}).get("text", ""),
                    url=h.get("url"),
                    updated=datetime.fromtimestamp(h["updated"], UTC),
                    score=h.get("_rankingScore"),
                    text=h.get("text", ""),
                    keyword_match=keyword,
                    extra=h.get("extra") or {},
                    date=datetime.fromtimestamp(h["date"], UTC) if h.get("date") else None,
                    score_details=h.get("_rankingScoreDetails"),
                )
            )
        return hits

    def health(self) -> Health:
        try:
            self._call("GET", "/health", retry=False)
        except (httpx.HTTPError, MeilisearchError) as exc:
            return Health.failing(f"Meilisearch at {self.config.url} is not reachable: {exc}")
        return Health.healthy()

    def close(self) -> None:
        self._http.close()

    # -- plumbing ------------------------------------------------------------------------

    def _call(self, method: str, path: str, *, retry: bool = True, **kwargs: Any) -> Any:
        """One request. Retried with backoff on connection errors and 5xx answers, as
        every write here is idempotent (documents are replaced by id)."""
        attempts = self.config.retries + 1 if retry else 1
        for attempt in range(1, attempts + 1):
            try:
                response = self._http.request(method, path, **kwargs)
            except httpx.TransportError:
                if attempt == attempts:
                    raise
            else:
                if response.status_code < 500 or attempt == attempts:
                    break
            time.sleep(min(0.5 * 2 ** (attempt - 1), 8.0))
        if response.is_error:
            raise MeilisearchError(
                f"Meilisearch {method} {path} failed ({response.status_code}): {response.text}"
            )
        return response.json() if response.content else None

    def wait_for_tasks(self) -> None:
        """Block until every queued task on this index is done (for tests and CLI runs)."""
        self.flush()
        tasks = self._call(
            "GET", "/tasks", params={"indexUids": self._uid, "statuses": "enqueued,processing"}
        )
        for task in tasks["results"]:
            self._wait(task)

    def _wait(self, task: dict[str, Any]) -> None:
        uid = task["taskUid"] if "taskUid" in task else task["uid"]
        state = self._settle(uid)
        if state["status"] != "succeeded":
            raise MeilisearchError(
                f"Meilisearch task {uid} {state['status']}: {state.get('error')}"
            )

    def _settle(self, uid: int) -> dict[str, Any]:
        """Poll a task until it is done, whatever the outcome."""
        deadline = time.monotonic() + self.config.task_timeout
        while time.monotonic() < deadline:
            state: dict[str, Any] = self._call("GET", f"/tasks/{uid}")
            if state["status"] in ("succeeded", "failed", "canceled"):
                return state
            time.sleep(0.05)
        raise MeilisearchError(
            f"Meilisearch task {uid} did not finish in {self.config.task_timeout}s"
        )


@dataclass
class _SourceWrites:
    """One source's writes: buffered, sent but not confirmed, and the first error."""

    buffer: list[str] = field(default_factory=list)  # JSON-encoded documents
    buffer_bytes: int = 0
    surplus: dict[int, list[str]] = field(default_factory=dict)  # chunk count -> items
    batched: set[str] = field(default_factory=set)  # item keys in the buffer
    tasks: list[int] = field(default_factory=list)
    error: Exception | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)
