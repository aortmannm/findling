"""From connector item to index: chunk, embed what is new, replace the item in the index.

Index writes may be buffered by the backend. An item counts as indexed (its content
hash is stored) only after the index confirms the write, so a crash or a failed
write never leaves an item marked as indexed that the index does not have.

Writes are confirmed per source, in batches: ``send`` hands a source's writes to the
index and returns once the batch before it is confirmed, so the next batch is
embedded while the index applies this one. ``flush`` waits for all of them.
"""

import json
import logging
import threading
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from seekloft.embed.base import Embedder
from seekloft.index.base import INDEX_SCHEMA, Index, IndexChunk
from seekloft.ingest.chunk import chunk_text, text_hash
from seekloft.offline import OfflineStore
from seekloft.sdk.models import Item
from seekloft.state import StateStore

log = logging.getLogger("seekloft.ingest")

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
        #: Per source: writes not sent yet (item id -> content hash, None for a
        #: removal), actions waiting for them, and batches sent but not confirmed.
        self._open: dict[str, dict[str, str | None]] = {}
        self._actions: dict[str, list[Callable[[], None]]] = {}
        self._sent: dict[str, deque[_Batch]] = {}
        self._lock = threading.Lock()

    def unsent(self, source: str) -> int:
        """How many of ``source``'s writes have not been sent yet."""
        with self._lock:
            return len(self._open.get(source, ()))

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
        previous = self._content_hash(source, item.id)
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
                    keywords=tuple(item.keywords),
                )
                for c, v in zip(chunks, vectors, strict=True)
            ],
            existing=previous is not None,
        )
        with self._lock:
            self._open.setdefault(source, {})[item.id] = key
        if self.offline:
            self.offline.record(source, item)
        return True

    def delete(self, source: str, item_id: str) -> None:
        self.index.replace_item(source, item_id, [])
        with self._lock:
            self._open.setdefault(source, {})[item_id] = None
        if self.offline:
            self.offline.forget(source, item_id)

    def send(self, source: str) -> None:
        """Send ``source``'s writes, then wait until the batch before them is confirmed.

        At most one batch per source is left in flight: the index applies it while the
        caller embeds the next one. If the index reports a failed write, this raises,
        and nothing of the source that is not confirmed yet gets recorded: those items
        still look new or changed, and the next sync writes them again.
        """
        with self._lock:
            items = self._open.pop(source, {})
            actions = self._actions.pop(source, [])
            sent = self._sent.setdefault(source, deque())
        wait = self.index.send(source)
        with self._lock:
            sent.append(_Batch(wait, items, actions))
        while len(sent) > 1:
            self._confirm(source, sent)

    def flush(self, source: str | None = None) -> None:
        """Send and confirm every write of ``source`` (of every source if None)."""
        with self._lock:
            sources = [source] if source else list(self._open.keys() | self._sent.keys())
        for name in sources:
            self.send(name)
            sent = self._sent[name]
            while sent:
                self._confirm(name, sent)

    def after_confirmed(self, source: str, action: Callable[[], None]) -> None:
        """Run ``action`` once every write of ``source`` so far is confirmed (in order).

        A sync stores its bookmark this way: a restart resumes after it only if the
        index has everything before it.
        """
        with self._lock:
            if self._open.get(source) or self._actions.get(source):
                self._actions.setdefault(source, []).append(action)
                return
            if sent := self._sent.get(source):
                sent[-1].actions.append(action)
                return
        action()

    def discard(self, source: str) -> None:
        """Forget ``source``'s writes not confirmed yet (after its sync failed)."""
        with self._lock:
            self._open.pop(source, None)
            self._actions.pop(source, None)
            self._sent.pop(source, None)

    def _confirm(self, source: str, sent: "deque[_Batch]") -> None:
        batch = sent[0]
        try:
            batch.wait()
        except Exception:
            log.warning("index writes failed; they are retried on the next sync")
            self.discard(source)
            raise
        self.state.set_items((source, item_id, key) for item_id, key in batch.items.items())
        with self._lock:
            sent.popleft()
        for action in batch.actions:
            action()

    def _content_hash(self, source: str, item_id: str) -> str | None:
        """The hash last written for the item, confirmed or not."""
        with self._lock:
            if item_id in (open_ := self._open.get(source, {})):
                return open_[item_id]
            for batch in reversed(list(self._sent.get(source, ()))):
                if item_id in batch.items:
                    return batch.items[item_id]
        return self.state.content_hash(source, item_id)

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


@dataclass
class _Batch:
    """Writes of one source handed to the index, waiting for its confirmation."""

    wait: Callable[[], None]
    items: dict[str, str | None]
    actions: list[Callable[[], None]] = field(default_factory=list)


def _content_hash(item: Item, inputs: Sequence[str]) -> str:
    meta = json.dumps(
        [
            item.kind,
            item.url,
            item.updated.isoformat(),
            item.date.isoformat() if item.date else None,
            list(item.tags),
            dict(item.extra),
            *([list(item.keywords)] if item.keywords else []),  # older hashes stay valid
        ],
        sort_keys=True,
        default=str,
    )
    return text_hash("\0".join([meta, *inputs]))
