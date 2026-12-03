import json

import httpx
import pytest

from findling.embed.ollama import OllamaEmbedder
from findling.embed.openai import OpenAIEmbedder


def vectors_for(texts: list[str]) -> list[list[float]]:
    return [[float(len(t)), 1.0, 0.0] for t in texts]


def test_ollama_batches_and_prefixes() -> None:
    batches: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.path == "/api/embed"
        assert body["model"] == "bge-m3"
        batches.append(body["input"])
        return httpx.Response(200, json={"embeddings": vectors_for(body["input"])})

    config = OllamaEmbedder.Config(batch_size=2, document_prefix="passage: ")
    embedder = OllamaEmbedder(config, transport=httpx.MockTransport(handler))
    vectors = embedder.embed_documents(["a", "bb", "ccc"])
    assert batches == [["passage: a", "passage: bb"], ["passage: ccc"]]
    assert [v[0] for v in vectors] == [10.0, 11.0, 12.0]
    assert embedder.dimensions == 3


def test_openai_compatible_server_with_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/embeddings"
        assert request.headers["Authorization"] == "Bearer local-key"
        texts = json.loads(request.content)["input"]
        data = [{"index": i, "embedding": v} for i, v in enumerate(vectors_for(texts))]
        return httpx.Response(200, json={"data": list(reversed(data))})

    config = OpenAIEmbedder.Config(url="http://192.0.2.7:8080/v1", model="e5", api_key="local-key")
    embedder = OpenAIEmbedder(config, transport=httpx.MockTransport(handler))
    assert [v[0] for v in embedder.embed_documents(["a", "bb"])] == [1.0, 2.0]


def test_a_short_answer_from_the_server_is_an_error() -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"embeddings": [[1.0]]}))
    embedder = OllamaEmbedder(OllamaEmbedder.Config(), transport=transport)
    with pytest.raises(ValueError, match="1 vectors for 2 texts"):
        embedder.embed_documents(["a", "b"])


def test_the_id_changes_with_model_and_prefixes() -> None:
    plain = OllamaEmbedder(OllamaEmbedder.Config())
    prefixed = OllamaEmbedder(OllamaEmbedder.Config(query_prefix="query: "))
    other = OllamaEmbedder(OllamaEmbedder.Config(model="nomic-embed-text"))
    assert len({plain.id, prefixed.id, other.id}) == 3
