"""Embeddings from any OpenAI-compatible `/v1/embeddings` server (llama.cpp, vLLM, ...)."""

import httpx
from pydantic import SecretStr

from findling.embed.remote import RemoteConfig, RemoteEmbedder
from findling.sdk.http import HeaderAuth, HttpClient


class OpenAIEmbedder(RemoteEmbedder):
    kind = "openai"

    class Config(RemoteConfig):
        api_key: SecretStr | None = None

    def __init__(self, config: Config, *, transport: httpx.BaseTransport | None = None) -> None:
        self.config = config
        auth = HeaderAuth(config.api_key.get_secret_value()) if config.api_key else None
        self.http = HttpClient(
            config.url.rstrip("/") + "/", auth=auth, timeout=config.timeout, transport=transport
        )

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        body = self.http.post_readonly(
            "embeddings", json={"model": self.config.model, "input": texts}
        )
        data = sorted(body.json()["data"], key=lambda d: d["index"])
        return [d["embedding"] for d in data]
