"""Saving a source from the setup page: tested first, stored server-side, applied at once."""

import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from recallo.config import ConnectorSection
from recallo.connectors.registry import discover
from recallo.runtime import Runtime
from recallo.sources import SavedSources

SECRET = "hook-secret-never-shown"


@pytest.fixture
def notes_dir(tmp_path: Path, runtime: Runtime) -> Path:
    runtime.registry = discover()
    runtime.saved = SavedSources(tmp_path / "data" / "sources.json")
    runtime.engine.pipeline.prepare()
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "Backup.md").write_text("# Backup wiederherstellen\n\nSnapshot wählen.")
    return folder


def body(folder: Path, **settings: object) -> dict[str, object]:
    return {
        "type": "markdown",
        "source": "runbooks",
        "settings": {
            "path": str(folder),
            "link_template": "http://git.example/runbooks/{path}",
            "webhook_secret": SECRET,
            **settings,
        },
    }


def test_a_working_source_is_saved_and_starts_at_once(
    client: TestClient, runtime: Runtime, notes_dir: Path
) -> None:
    response = client.post("/api/v1/sources", json=body(notes_dir))
    assert response.status_code == 200, response.text
    source = next(s for s in response.json()["sources"] if s["name"] == "runbooks")
    assert (source["saved"], source["error"]) == (True, None)
    assert "runbooks" in runtime.connectors, "applied without a restart"
    assert SECRET not in response.text
    stored = runtime.saved.path
    assert stat.S_IMODE(stored.stat().st_mode) == 0o600
    assert SECRET in stored.read_text(), "kept on the server for the connector"


def test_a_failing_test_saves_nothing(
    client: TestClient, runtime: Runtime, notes_dir: Path
) -> None:
    response = client.post("/api/v1/sources", json=body(notes_dir / "missing"))
    assert response.status_code == 400
    assert "is not a folder" in response.json()["detail"]
    assert runtime.saved.load() == {}


def test_names_from_recallo_toml_cannot_be_overwritten(
    client: TestClient, runtime: Runtime, notes_dir: Path
) -> None:
    runtime.settings.connectors = {"runbooks": ConnectorSection(type="markdown")}
    assert client.post("/api/v1/sources", json=body(notes_dir)).status_code == 409


def test_removing_a_saved_source_also_removes_its_items(
    client: TestClient, runtime: Runtime, notes_dir: Path
) -> None:
    client.post("/api/v1/sources", json=body(notes_dir))
    runtime.engine.sync("runbooks", runtime.connectors["runbooks"])
    assert runtime.state.item_ids("runbooks") == {"Backup.md"}
    assert client.delete("/api/v1/sources/runbooks").status_code == 200
    assert runtime.state.item_ids("runbooks") == set()
    assert "runbooks" not in runtime.connectors
    assert client.delete("/api/v1/sources/runbooks").status_code == 404


def test_only_admins_save_sources(client: TestClient, notes_dir: Path) -> None:
    client.post("/api/v1/admin/users", json={"username": "kim", "password": "kim's long password"})
    with TestClient(client.app, headers={"X-Recallo-CSRF": "1"}) as kim:
        kim.post("/api/v1/auth/login", json={"username": "kim", "password": "kim's long password"})
        assert kim.post("/api/v1/sources", json=body(notes_dir)).status_code == 403
