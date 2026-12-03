"""Fixtures shared by the API tests: a runtime with in-memory parts, and a client."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from findling.api.app import create_app
from findling.config import Settings
from findling.ingest.extract import Extractors
from findling.ingest.pipeline import Pipeline
from findling.runtime import Runtime
from findling.state import StateStore
from findling.sync import SyncEngine
from tests.support import CountingEmbedder, ListConnector, MemoryIndex

ADMIN_PASSWORD = "correct horse battery staple"


@pytest.fixture
def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Runtime:
    """In-memory parts. Several test clients may share it, so their shutdown keeps it open."""
    index, state, embedder = MemoryIndex(), StateStore(":memory:"), CountingEmbedder()
    runtime = Runtime(
        settings=Settings(data_dir=tmp_path),
        state=state,
        index=index,
        embedder=embedder,
        extractors=Extractors([]),
        connectors={"notes": ListConnector()},
        engine=SyncEngine(Pipeline(index, embedder, state), state),
    )
    monkeypatch.setattr(runtime, "close", lambda: None)
    return runtime


@pytest.fixture
def client(runtime: Runtime) -> Iterator[TestClient]:
    """Signed in as an admin, sending the CSRF header like the web app does."""
    with TestClient(
        create_app(lambda: runtime, background_sync=False), headers={"X-Findling-CSRF": "1"}
    ) as client:
        runtime.auth.create_user("admin", ADMIN_PASSWORD, "admin")
        signed_in = client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}
        )
        assert signed_in.status_code == 200, signed_in.text
        yield client


@pytest.fixture
def anonymous(runtime: Runtime) -> Iterator[TestClient]:
    with TestClient(
        create_app(lambda: runtime, background_sync=False), headers={"X-Findling-CSRF": "1"}
    ) as client:
        yield client
