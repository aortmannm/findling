"""Shared plumbing for embedders that call a model server over HTTP."""

from collections.abc import Callable, Sequence
from functools import cached_property

from pydantic import BaseModel, ConfigDict, Field

from findling.sdk.http import HttpClient


class RemoteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    model: str
    batch_size: int = Field(32, ge=1)
    timeout: float = Field(60.0, gt=0)
    query_prefix: str = ""
    document_prefix: str = ""


class RemoteEmbedder:
    """Batches requests and applies prefixes; subclasses implement :meth:`_embed_batch`."""

    kind: str
    config: RemoteConfig
    http: HttpClient

    @property
    def id(self) -> str:
        c = self.config
        return f"{self.kind}:{c.model}:{c.query_prefix}|{c.document_prefix}"

    @cached_property
    def dimensions(self) -> int:
        return len(self.embed_query("dimensions probe"))

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return _batched(
            [self.config.document_prefix + t for t in texts],
            self.config.batch_size,
            self._embed_batch,
        )

    def embed_query(self, text: str) -> list[float]:
        return self._embed_batch([self.config.query_prefix + text])[0]

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError


def _batched(
    texts: list[str], size: int, embed: Callable[[list[str]], list[list[float]]]
) -> list[list[float]]:
    out: list[list[float]] = []
    for start in range(0, len(texts), size):
        batch = texts[start : start + size]
        vectors = embed(batch)
        if len(vectors) != len(batch):
            raise ValueError(
                f"embedding server returned {len(vectors)} vectors for {len(batch)} texts"
            )
        out.extend(vectors)
    return out
