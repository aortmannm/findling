"""Embeddings from an Ollama server, e.g. ``bge-m3`` on a GPU."""

from typing import cast

import httpx

from findling.embed.remote import RemoteConfig, RemoteEmbedder
from findling.sdk.http import HttpClient


class OllamaEmbedder(RemoteEmbedder):
    kind = "ollama"

    class Config(RemoteConfig):
        url: str = "http://localhost:11434"
        model: str = "bge-m3"

    def __init__(self, config: Config, *, transport: httpx.BaseTransport | None = None) -> None:
        self.config = config
        self.http = HttpClient(config.url, timeout=config.timeout, transport=transport)

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        body = self.http.post_readonly(
            "/api/embed", json={"model": self.config.model, "input": texts}
        )
        return cast(list[list[float]], body.json()["embeddings"])
