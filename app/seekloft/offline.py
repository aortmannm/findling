"""The phone's offline copy: every item's text plus one small vector, synced as deltas.

Each change to the index also lands in the state database with a rising sequence
number; ``/api/v1/offline/bundle?since=<seq>`` returns what changed after it.
Vectors come from a small multilingual model that the PWA runs in the browser
too, so the phone can embed a query without the server. They are normalised and
stored as int8 (384 bytes per item).

Indexing only queues an item for the copy. Its vector is computed later, in
batches, when no sync is running (``catch_up``), so a large first import embeds
each item once and the second model isn't even loaded until the index is done.
An item enters the bundle once it has its vector.

An ``epoch`` identifies the current copy. It changes when the server rebuilds its
state or the bundle ``FORMAT`` changes, and a phone that sees a new epoch starts
over instead of applying deltas.
"""

import base64
import hashlib
import json
import math
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from seekloft.embed.base import Embedder
from seekloft.ingest.chunk import text_hash
from seekloft.sdk.models import Item
from seekloft.state import StateStore

#: Version of the bundle's item shape. Bump it when an item's fields change in a way
#: old copies can't be patched with deltas: it is part of the epoch, so every phone
#: then fetches its copy anew.
FORMAT = 1

DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

#: Files the browser needs, in the layout transformers.js expects -> name in the cache.
MODEL_FILES = {
    "config.json": "config.json",
    "tokenizer.json": "tokenizer.json",
    "tokenizer_config.json": "tokenizer_config.json",
    "special_tokens_map.json": "special_tokens_map.json",
    "onnx/model.onnx": "model_optimized.onnx",
}


class OfflineSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(True, description="Keep an offline copy for the PWA.")
    model: str = Field(DEFAULT_MODEL, description="Small model the browser runs for queries.")
    max_text_chars: int = Field(
        20_000, ge=0, description="Text per item in the offline copy; longer text is cut."
    )
    max_age_days: int | None = Field(
        None,
        ge=1,
        description="Only items from the last this many days go into the offline copy "
        "(by their date); default: all.",
    )


@dataclass(frozen=True, slots=True)
class Bundle:
    format: int
    epoch: str
    seq: int
    items: list[dict[str, Any]]
    deleted: list[dict[str, str]]
    more: bool
    remaining: int  # changes still to fetch after this page


class OfflineStore:
    def __init__(
        self,
        state: StateStore,
        embedder: Embedder,
        *,
        max_text_chars: int = 20_000,
        max_age_days: int | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        on_idle: Callable[[], None] | None = None,
    ) -> None:
        self.state = state
        #: Called once the queue is empty after work, e.g. to free the small model.
        self._on_idle = on_idle
        self._worked = False
        self.embedder = embedder
        self.max_text_chars = max_text_chars
        self.max_age = timedelta(days=max_age_days) if max_age_days else None
        self._clock = clock

    def has(self, source: str, item_id: str) -> bool:
        return self.state.has_offline(source, item_id)

    def record(self, source: str, item: Item) -> None:
        """Queue the item for the copy (its vector follows in ``catch_up``)."""
        if self.max_age is not None and item.updated < self._clock() - self.max_age:
            if self.has(source, item.id):
                self.forget(source, item.id)  # changed, but now too old for the copy
            return
        doc = {
            "source": source,
            "id": item.id,
            "kind": item.kind,
            "title": item.title,
            "text": item.text[: self.max_text_chars],
            "url": item.url,
            "updated": item.updated.isoformat(),
            "date": date.isoformat() if (date := item.effective_date) else None,
            "tags": item.tags,
            "extra": item.extra,
        }
        self.state.put_offline(source, item.id, json.dumps(doc, ensure_ascii=False), None)

    def catch_up(self, batch: int = 64) -> int:
        """Embed up to ``batch`` queued items in one go; returns how many were waiting."""
        waiting = self.state.offline_waiting(batch)
        if not waiting:
            if self._worked and self._on_idle is not None:
                self._on_idle()
            self._worked = False
            return 0
        self._worked = True
        texts = [_embedded_text(doc) for _, _, doc in waiting]
        vectors = self._vectors(texts)
        self.state.set_offline_vectors(
            (source, item_id, doc, _int8(vector))
            for (source, item_id, doc), vector in zip(waiting, vectors, strict=True)
        )
        return len(waiting)

    def item_extra(self, source: str, item_id: str) -> dict[str, Any] | None:
        """The stored item's ``extra``, or ``None`` if the item is not in the copy."""
        doc = self.state.offline_doc(source, item_id)
        if doc is None:
            return None
        extra: dict[str, Any] = json.loads(doc).get("extra", {})
        return extra

    def forget(self, source: str, item_id: str) -> None:
        self.state.delete_offline(source, item_id)

    def bundle(
        self,
        *,
        epoch: str | None,
        since: int,
        sources: Collection[str],
        user: str,
        limit: int = 500,
    ) -> Bundle:
        """Changes after ``since`` in the sources ``user`` may see.

        The epoch covers the user and their ``sources``: when a source is no longer
        shared with them, the epoch changes and the phone starts over, so nothing of
        that source stays on it.
        """
        allowed = sorted(sources)
        scope = hashlib.sha256(json.dumps([user, allowed]).encode()).hexdigest()[:16]
        current = f"{FORMAT}.{self.state.offline_epoch()}.{scope}"
        if epoch != current:
            since = 0  # a new copy: the phone starts over
        rows = self.state.offline_since(since, limit + 1, allowed)
        more = len(rows) > limit
        rows = rows[:limit]
        items, deleted = [], []
        for seq, source, item_id, doc, vector in rows:
            if doc is None:
                deleted.append({"source": source, "id": item_id})
            else:
                data = json.loads(doc)
                data["vector"] = base64.b64encode(vector or b"").decode()
                items.append(data)
            since = seq
        return Bundle(
            format=FORMAT,
            epoch=current,
            seq=since,
            items=items,
            deleted=deleted,
            more=more,
            remaining=self.state.offline_count_since(since, allowed) if more else 0,
        )

    def _vectors(self, texts: list[str]) -> list[list[float]]:
        keys = [text_hash(f"{self.embedder.id}\0{t}") for t in texts]
        cached = self.state.cached_vectors(keys)
        missing = {k: t for k, t in zip(keys, texts, strict=True) if k not in cached}
        if missing:
            fresh = dict(
                zip(missing, self.embedder.embed_documents(list(missing.values())), strict=True)
            )
            self.state.cache_vectors(fresh)
            cached.update(fresh)
        return [cached[k] for k in keys]


def _embedded_text(doc: str) -> str:
    data = json.loads(doc)
    return f"{data['title']}\n\n{data['text'][:2000]}"


def _int8(vector: list[float]) -> bytes:
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return bytes((round(x / norm * 127) & 0xFF) for x in vector)


def model_file(model_dir: Path, published: str) -> Path | None:
    """The cached model file behind a path the browser asks for, if it is one we publish."""
    name = MODEL_FILES.get(published)
    if name is None:
        return None
    path = model_dir / name
    return path if path.is_file() else None
