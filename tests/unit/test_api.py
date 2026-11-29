from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from recallo.api.app import create_app
from recallo.config import Settings
from recallo.index.meilisearch import MeilisearchError
from recallo.ingest.extract import Extractors
from recallo.ingest.pipeline import Pipeline
from recallo.offline import OfflineStore
from recallo.runtime import Runtime
from recallo.sdk import ConnectorConfig
from recallo.state import StateStore
from recallo.sync import SyncEngine, SyncReport
from tests.support import CountingEmbedder, ListConnector, MemoryIndex


@pytest.fixture
def runtime(tmp_path: Path) -> Runtime:
    index, state, embedder = MemoryIndex(), StateStore(":memory:"), CountingEmbedder()
    return Runtime(
        settings=Settings(data_dir=tmp_path),
        state=state,
        index=index,
        embedder=embedder,
        extractors=Extractors([]),
        connectors={"notes": ListConnector()},
        engine=SyncEngine(Pipeline(index, embedder, state), state),
    )


@pytest.fixture
def client(runtime: Runtime) -> Iterator[TestClient]:
    with TestClient(create_app(lambda: runtime, background_sync=False)) as client:
        yield client


def test_health_is_versioned_under_api_v1(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert client.get("/api/v1/openapi.json").status_code == 200


def test_status_reports_each_source(client: TestClient, runtime: Runtime) -> None:
    body = client.get("/api/v1/status").json()
    assert body["ok"] is True
    assert body["sources"] == [
        {
            "name": "notes",
            "type": "list",
            "has_originals": False,
            "last_sync": None,
            "last_error": None,
        }
    ]
    runtime.last_reports["notes"] = SyncReport("notes", error="ConnectionError: down")
    body = client.get("/api/v1/status").json()
    assert body["ok"] is False
    assert body["sources"][0]["last_error"] == "ConnectionError: down"


def test_search_returns_hits_with_deep_links(client: TestClient, runtime: Runtime) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("a", "Federgabel Einstellungen")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    response = client.get("/api/v1/search", params={"q": "federgabel"})
    assert response.status_code == 200
    [hit] = response.json()["hits"]
    assert (hit["source"], hit["id"], hit["url"]) == ("notes", "a", "http://list.example/a")
    assert "embed;dur=" in response.headers["Server-Timing"]


def test_empty_query_returns_nothing_without_embedding(
    client: TestClient, runtime: Runtime
) -> None:
    assert client.get("/api/v1/search", params={"q": "  "}).json()["hits"] == []


def test_webhooks_need_the_configured_secret(client: TestClient, runtime: Runtime) -> None:
    assert client.post("/api/v1/hooks/notes", json={}).status_code == 404  # not enabled
    connector = runtime.connectors["notes"]
    connector.config = ConnectorConfig(webhook_secret="hook-secret")
    assert client.post("/api/v1/hooks/notes", json={}).status_code == 403
    response = client.post(
        "/api/v1/hooks/notes", json={}, headers={"X-Recallo-Secret": "hook-secret"}
    )
    assert response.status_code == 404  # ListConnector has no webhook support
    assert "no webhook support" in response.json()["detail"]


def test_serves_the_built_web_app(runtime: Runtime, tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<title>Recallo</title>")
    app = create_app(lambda: runtime, background_sync=False, web_dir=tmp_path)
    with TestClient(app) as client:
        assert "<title>Recallo</title>" in client.get("/").text
        assert client.get("/api/v1/health").status_code == 200


def test_search_says_when_the_index_is_not_ready(client: TestClient, runtime: Runtime) -> None:
    def broken(query: object) -> list[object]:
        raise MeilisearchError("Index `recallo` not found.")

    runtime.index.search = broken  # type: ignore[method-assign,assignment]
    response = client.get("/api/v1/search", params={"q": "zelt"})
    assert response.status_code == 503
    assert "/api/v1/status" in response.json()["detail"]


def test_setup_api_lists_types_and_checks_settings(client: TestClient) -> None:
    types = {t["type"]: t for t in client.get("/api/v1/connectors").json()}
    assert "url" in types["paperless"]["settings_schema"]["properties"]
    response = client.post(
        "/api/v1/connectors/paperless/check", json={"source": "docs", "settings": {}}
    )
    assert response.json()["ok"] is False
    assert "url: Field required" in response.json()["detail"]


def test_setup_api_can_be_switched_off(client: TestClient, runtime: Runtime) -> None:
    runtime.settings.setup_enabled = False
    assert client.get("/api/v1/connectors").status_code == 404


def test_an_access_token_protects_the_api(client: TestClient, runtime: Runtime) -> None:
    runtime.settings.access_token = SecretStr("let-me-in")
    assert client.get("/api/v1/search", params={"q": "x"}).status_code == 401
    assert client.get("/api/v1/status").status_code == 401
    wrong = {"Authorization": "Bearer nope"}
    assert client.get("/api/v1/status", headers=wrong).status_code == 401
    right = {"Authorization": "Bearer let-me-in"}
    assert client.get("/api/v1/status", headers=right).status_code == 200
    assert client.get("/api/v1/health").status_code == 200
    assert client.post("/api/v1/hooks/notes", json={}).status_code == 404  # own secret


def test_offline_bundle_endpoint(client: TestClient, runtime: Runtime) -> None:
    assert client.get("/api/v1/offline/bundle").status_code == 404  # disabled
    runtime.offline = OfflineStore(runtime.state, CountingEmbedder("small"))
    runtime.engine.pipeline.offline = runtime.offline
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("a", "Packliste")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    body = client.get("/api/v1/offline/bundle").json()
    assert [i["title"] for i in body["items"]] == ["Packliste"]
    again = client.get(
        "/api/v1/offline/bundle", params={"since": body["seq"], "epoch": body["epoch"]}
    )
    assert again.json()["items"] == []
    assert client.get("/api/v1/offline/model/../state.sqlite").status_code == 404
