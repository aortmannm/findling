import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime

import httpx
from fastapi.testclient import TestClient

from findling.answer.base import Passage
from findling.answer.ollama import OllamaAnswerer
from findling.runtime import Runtime
from tests.support import ListConnector


class EchoAnswerer:
    def __init__(self) -> None:
        self.seen: list[Passage] = []

    def answer(self, question: str, passages: Sequence[Passage]) -> Iterator[str]:
        self.seen = list(passages)
        yield "Laut Notiz "
        yield "[1]."


def lines(response: httpx.Response) -> list[dict[str, object]]:
    return [json.loads(line) for line in response.text.splitlines()]


def test_ask_streams_sources_then_the_answer(client: TestClient, runtime: Runtime) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("a", "Federgabel Einstellungen")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    answerer = EchoAnswerer()
    runtime.answerer = answerer
    response = client.post("/api/v1/ask", json={"question": "federgabel"})
    assert response.headers["content-type"] == "application/x-ndjson"
    first, *rest = lines(response)
    assert first == {
        "sources": [
            {
                "number": 1,
                "title": "Federgabel Einstellungen",
                "source": "notes",
                "url": "http://list.example/a",
            }
        ]
    }
    assert rest == [{"text": "Laut Notiz "}, {"text": "[1]."}, {"done": True}]
    assert answerer.seen[0].text == "Federgabel Einstellungen body"


def test_ask_answers_only_from_the_chosen_time_range(client: TestClient, runtime: Runtime) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("old", "Federgabel alt", date=datetime(2024, 5, 1, tzinfo=UTC))
    connector.put("new", "Federgabel neu", date=datetime(2026, 5, 1, tzinfo=UTC))
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    answerer = EchoAnswerer()
    runtime.answerer = answerer
    body = {"question": "federgabel", "from": "2026-01-01", "to": "2026-12-31"}
    client.post("/api/v1/ask", json=body)
    assert [p.title for p in answerer.seen] == ["Federgabel neu"]
    inverted = {**body, "from": "2027-01-01"}
    assert client.post("/api/v1/ask", json=inverted).status_code == 400


def test_ask_without_a_model_is_not_found(client: TestClient) -> None:
    assert client.post("/api/v1/ask", json={"question": "x"}).status_code == 404


def test_ollama_answerer_streams_chat_chunks() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == "qwen3:4b"
        assert body["stream"] is True
        assert "[1] Zelt (notes)" in body["messages"][1]["content"]
        chunks = [
            {"message": {"content": "Im "}},
            {"message": {"content": "Keller [1]."}},
            {"done": True},
        ]
        return httpx.Response(200, text="\n".join(json.dumps(c) for c in chunks))

    answerer = OllamaAnswerer(OllamaAnswerer.Config(), transport=httpx.MockTransport(handler))
    text = "".join(answerer.answer("Wo ist das Zelt?", [Passage(1, "Zelt", "notes", "Im Keller")]))
    assert text == "Im Keller [1]."
