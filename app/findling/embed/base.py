"""The embedder interface."""

from collections.abc import Sequence
from typing import Protocol


class Embedder(Protocol):
    @property
    def id(self) -> str:
        """Identifies the vector space. It changes whenever vectors become incomparable
        (another model, another prefix), which makes Findling re-embed everything."""

    @property
    def dimensions(self) -> int: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...
