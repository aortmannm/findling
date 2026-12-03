"""From connector item to index: chunk, embed what is new, replace the item in the index."""

import json
import logging
import threading
from collections.abc import Sequence

from findling.embed.base import Embedder
from findling.index.base import INDEX_SCHEMA, Index, IndexChunk
from findling.ingest.chunk import chunk_text, text_hash
from findling.offline import OfflineStore
from findling.sdk.models import Item
from findling.state import StateStore

log = logging.getLogger("findling.ingest")

_EMBEDDER_KEY = "embedder"
_SCHEMA_KEY = "index_schema"


class Pipeline:
    def __init__(
        self,
        index: Index,
        embedder: Embedder,
        state: StateStore,
        *,
        chunk_size: int = 1000,
        chunk_overlap: int = 150,
        offline: OfflineStore | None = None,
        max_text_chars: int = 200_000,
    ) -> None:
        self.offline = offline
        #: Text beyond this is not embedded: a 20 MB log would otherwise keep the
        #: embedder busy for an hour and stall the whole sync.
        self.max_text_chars = max_text_chars
        self.index = index
        self.embedder = embedder
        self.state = state
        self._chunking = (chunk_size, chunk_overlap)
        #: Sources sync in parallel, but embedding is CPU- or GPU-bound: one batch at a
        #: time keeps parallel syncs from thrashing. Search queries don't take this lock.
        self._embedding = threading.Lock()

    def prepare(self, *, reindex: bool = False) -> None:
        """Set up the index. A new embedder, a new ``INDEX_SCHEMA`` (or ``reindex``)
        drops all indexed content, so every source syncs again in full."""
        embedder = self.state.meta(_EMBEDDER_KEY)
        new_embedder = embedder not in (None, self.embedder.id)
        # An index from before the schema was versioned holds version 1 documents.
        schema = self.state.meta(_SCHEMA_KEY) or ("1" if embedder else None)
        new_schema = schema not in (None, str(INDEX_SCHEMA))
        reset = reindex or new_embedder or new_schema
        if new_embedder:
            log.info(
                "embedder changed, re-indexing everything", extra={"embedder": self.embedder.id}
            )
        if new_schema:
            log.info(
                "index schema changed, re-indexing everything",
                extra={"from": schema, "to": INDEX_SCHEMA},
            )
        self.index.setup(self.embedder.dimensions, reset=reset)
        if reset:
            self.state.reset_index_state()
        self.state.set_meta(_EMBEDDER_KEY, self.embedder.id)
        self.state.set_meta(_SCHEMA_KEY, str(INDEX_SCHEMA))

    def upsert(self, source: str, item: Item) -> bool:
        """Index ``item``. Returns False if it was unchanged and nothing was done."""
        size, overlap = self._chunking
        text = item.text[: self.max_text_chars] if self.max_text_chars else item.text
        chunks = chunk_text(text, size=size, overlap=overlap)
        if not chunks:  # no body text: the title alone is still worth finding
            chunks = chunk_text(item.title, size=size, overlap=overlap)
        inputs = [f"{item.title}\n\n{c.text}" for c in chunks]
        key = _content_hash(item, inputs)
        previous = self.state.content_hash(source, item.id)
        if previous == key:
            if self.offline and not self.offline.has(source, item.id):
                self.offline.record(source, item)  # offline copy switched on later
            return False
        vectors = self._vectors(inputs)
        self.index.replace_item(
            source,
            item.id,
            [
                IndexChunk(
                    source=source,
                    item_id=item.id,
                    chunk_no=c.no,
                    kind=item.kind,
                    title=item.title,
                    text=c.text,
                    url=item.url,
                    updated=item.updated,
                    vector=v,
                    tags=tuple(item.tags),
                    extra=dict(item.extra),
                    date=item.effective_date,
                )
                for c, v in zip(chunks, vectors, strict=True)
            ],
            existing=previous is not None,
        )
        self.state.set_item(source, item.id, key)
        if self.offline:
            self.offline.record(source, item)
        return True

    def delete(self, source: str, item_id: str) -> None:
        self.index.replace_item(source, item_id, [])
        self.state.forget_item(source, item_id)
        if self.offline:
            self.offline.forget(source, item_id)

    def _vectors(self, inputs: Sequence[str]) -> list[list[float]]:
        # The embedder's id is part of the key: two models never share a cached vector.
        hashes = [text_hash(f"{self.embedder.id}\0{t}") for t in inputs]
        cached = self.state.cached_vectors(hashes)
        missing = {h: t for h, t in zip(hashes, inputs, strict=True) if h not in cached}
        if missing:
            with self._embedding:
                fresh = self.embedder.embed_documents(list(missing.values()))
            new = dict(zip(missing, fresh, strict=True))
            self.state.cache_vectors(new)
            cached.update(new)
        return [cached[h] for h in hashes]


def _content_hash(item: Item, inputs: Sequence[str]) -> str:
    meta = json.dumps(
        [
            item.kind,
            item.url,
            item.updated.isoformat(),
            item.date.isoformat() if item.date else None,
            list(item.tags),
            dict(item.extra),
        ],
        sort_keys=True,
        default=str,
    )
    return text_hash("\0".join([meta, *inputs]))
