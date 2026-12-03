"""Meilisearch backend: hybrid keyword + vector search with vectors supplied by Findling."""

import functools
import hashlib
import json
import logging
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from findling.errors import FindlingError
from findling.health import Health
from findling.index.base import IndexChunk, SearchHit, SearchQuery

EMBEDDER = "default"
DEFAULT_INDEX = "findling"
LEGACY_INDEX = "recallo"  # the default before the rename; kept so no re-index is needed

log = logging.getLogger("findling.index.meilisearch")


class MeilisearchError(FindlingError):
    pass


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
        timeout: float = 10.0
        task_timeout: float = 600.0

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
            "searchableAttributes": ["title", "text", "tags"],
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
        }
        self._wait(self._call("PATCH", f"/indexes/{self._uid}/settings", json=settings))

    # -- writes --------------------------------------------------------------------------

    def replace_item(
        self, source: str, item_id: str, chunks: Sequence[IndexChunk], *, existing: bool = True
    ) -> None:
        key = item_key(source, item_id)
        documents = f"/indexes/{self._uid}/documents"
        # Adding first overwrites chunks 0..n-1 in place; then only surplus chunks of a
        # longer old version are deleted. Tasks on one index run in order. A new item
        # needs no delete at all, so Meilisearch can batch a full sync's additions.
        if chunks:
            self._call("POST", documents, json=[self._document(key, c) for c in chunks])
        if existing:
            surplus = f"item_key = '{key}' AND chunk_no >= {len(chunks)}"
            self._call("POST", f"{documents}/delete", json={"filter": surplus})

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
            "extra": dict(c.extra),
            "_vectors": {EMBEDDER: list(c.vector)},
        }

    # -- reads ---------------------------------------------------------------------------

    def search(self, query: SearchQuery) -> list[SearchHit]:
        body: dict[str, Any] = {
            "q": query.text,
            "limit": query.limit,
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
            "showRankingScoreDetails": True,  # tells keyword hits from meaning-only ones
            # Drop the most common words first when not all match ("Wie hoch ist die
            # Kaltmiete" keeps "Kaltmiete"); the default drops the last word first.
            "matchingStrategy": "frequency",
        }
        if query.vector is not None:
            body["vector"] = list(query.vector)
            body["hybrid"] = {"embedder": EMBEDDER, "semanticRatio": query.semantic_ratio}
        if query.sources:
            body["filter"] = f"source IN {json.dumps(list(query.sources))}"
        result = self._call("POST", f"/indexes/{self._uid}/search", json=body)
        hits: list[SearchHit] = []
        semantic = 0
        for h in result["hits"]:
            details = h.get("_rankingScoreDetails", {})
            keyword = "vectorSort" not in details
            if not keyword:
                similarity = details["vectorSort"].get("similarity", 0.0)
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
                    url=h["url"],
                    updated=datetime.fromtimestamp(h["updated"], UTC),
                    score=h.get("_rankingScore"),
                    text=h.get("text", ""),
                    keyword_match=keyword,
                    extra=h.get("extra") or {},
                    date=datetime.fromtimestamp(h["date"], UTC) if h.get("date") else None,
                )
            )
        return hits

    def health(self) -> Health:
        try:
            self._call("GET", "/health")
        except (httpx.HTTPError, MeilisearchError) as exc:
            return Health.failing(f"Meilisearch at {self.config.url} is not reachable: {exc}")
        return Health.healthy()

    def close(self) -> None:
        self._http.close()

    # -- plumbing ------------------------------------------------------------------------

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._http.request(method, path, **kwargs)
        if response.is_error:
            raise MeilisearchError(
                f"Meilisearch {method} {path} failed ({response.status_code}): {response.text}"
            )
        return response.json() if response.content else None

    def wait_for_tasks(self) -> None:
        """Block until every queued task on this index is done (for tests and CLI runs)."""
        tasks = self._call(
            "GET", "/tasks", params={"indexUids": self._uid, "statuses": "enqueued,processing"}
        )
        for task in tasks["results"]:
            self._wait(task)

    def _wait(self, task: dict[str, Any]) -> None:
        deadline = time.monotonic() + self.config.task_timeout
        uid = task["taskUid"] if "taskUid" in task else task["uid"]
        while time.monotonic() < deadline:
            state = self._call("GET", f"/tasks/{uid}")
            if state["status"] == "succeeded":
                return
            if state["status"] in ("failed", "canceled"):
                raise MeilisearchError(
                    f"Meilisearch task {uid} {state['status']}: {state.get('error')}"
                )
            time.sleep(0.05)
        raise MeilisearchError(
            f"Meilisearch task {uid} did not finish in {self.config.task_timeout}s"
        )
