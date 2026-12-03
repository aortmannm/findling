"""The phone's offline copy: every item's text plus one small vector, synced as deltas.

Each change to the index also lands in the state database with a rising sequence
number; ``/api/v1/offline/bundle?since=<seq>`` returns what changed after it.
Vectors come from a small multilingual model that the PWA runs in the browser
too, so the phone can embed a query without the server. They are normalised and
stored as int8 (384 bytes per item).

An ``epoch`` identifies the current copy. It changes when the server rebuilds its
state or the bundle ``FORMAT`` changes, and a phone that sees a new epoch starts
over instead of applying deltas.
"""

import base64
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from findling.embed.base import Embedder
from findling.ingest.chunk import text_hash
from findling.sdk.models import Item
from findling.state import StateStore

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


@dataclass(frozen=True, slots=True)
class Bundle:
    format: int
    epoch: str
    seq: int
    items: list[dict[str, Any]]
    deleted: list[dict[str, str]]
    more: bool


class OfflineStore:
    def __init__(
        self, state: StateStore, embedder: Embedder, *, max_text_chars: int = 20_000
    ) -> None:
        self.state = state
        self.embedder = embedder
        self.max_text_chars = max_text_chars

    def has(self, source: str, item_id: str) -> bool:
        return self.state.has_offline(source, item_id)

    def record(self, source: str, item: Item) -> None:
        text = item.text[: self.max_text_chars]
        doc = {
            "source": source,
            "id": item.id,
            "kind": item.kind,
            "title": item.title,
            "text": text,
            "url": item.url,
            "updated": item.updated.isoformat(),
            "date": date.isoformat() if (date := item.effective_date) else None,
            "tags": item.tags,
            "extra": item.extra,
        }
        vector = _int8(self._vector(f"{item.title}\n\n{text[:2000]}"))
        self.state.put_offline(source, item.id, json.dumps(doc, ensure_ascii=False), vector)

    def item_extra(self, source: str, item_id: str) -> dict[str, Any] | None:
        """The stored item's ``extra``, or ``None`` if the item is not in the copy."""
        doc = self.state.offline_doc(source, item_id)
        if doc is None:
            return None
        extra: dict[str, Any] = json.loads(doc).get("extra", {})
        return extra

    def forget(self, source: str, item_id: str) -> None:
        self.state.delete_offline(source, item_id)

    def bundle(self, *, epoch: str | None, since: int, limit: int = 500) -> Bundle:
        current = f"{FORMAT}.{self.state.offline_epoch()}"
        if epoch != current:
            since = 0  # a new copy: the phone starts over
        rows = self.state.offline_since(since, limit + 1)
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
            format=FORMAT, epoch=current, seq=since, items=items, deleted=deleted, more=more
        )

    def _vector(self, text: str) -> list[float]:
        key = text_hash(f"{self.embedder.id}\0{text}")
        cached = self.state.cached_vectors([key])
        if key in cached:
            return cached[key]
        [vector] = self.embedder.embed_documents([text])
        self.state.cache_vectors({key: vector})
        return vector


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
