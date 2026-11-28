from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recallo.api.app import create_app
from recallo.config import Settings
from recallo.ingest.extract import Extractors
from recallo.ingest.pipeline import Pipeline
from recallo.runtime import Runtime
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
        {"name": "notes", "type": "list", "last_sync": None, "last_error": None}
    ]
    runtime.last_reports["notes"] = SyncReport("notes", error="ConnectionError: down")
    body = client.get("/api/v1/status").json()
    assert body["ok"] is False
    assert body["sources"][0]["last_error"] == "ConnectionError: down"
