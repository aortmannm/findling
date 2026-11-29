"""Fixtures shared by the API tests: a runtime with in-memory parts, and a client."""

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
from recallo.sync import SyncEngine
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
