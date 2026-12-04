"""Saving a source from the setup page: tested first, stored server-side, applied at once."""

import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from findling.config import ConnectorSection
from findling.connectors.registry import discover
from findling.crypto import SecretBox
from findling.runtime import Runtime
from findling.sources import SavedSources

SECRET = "hook-secret-never-shown"


@pytest.fixture
def notes_dir(tmp_path: Path, runtime: Runtime) -> Path:
    runtime.registry = discover()
    runtime.saved = SavedSources(tmp_path / "data" / "sources.json", SecretBox.generate())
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
    assert SECRET not in stored.read_text(), "encrypted at rest"
    assert runtime.connectors["runbooks"].config.webhook_secret.get_secret_value() == SECRET


def test_a_failing_test_saves_nothing(
    client: TestClient, runtime: Runtime, notes_dir: Path
) -> None:
    response = client.post("/api/v1/sources", json=body(notes_dir / "missing"))
    assert response.status_code == 400
    assert "is not a folder" in response.json()["error"]["message"]
    assert runtime.saved.load() == {}


def test_names_from_findling_toml_cannot_be_overwritten(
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


def test_users_cant_save_sources_that_point_anywhere(client: TestClient, notes_dir: Path) -> None:
    client.post("/api/v1/admin/users", json={"username": "kim", "password": "kim's long password"})
    with TestClient(client.app, headers={"X-Findling-CSRF": "1"}) as kim:
        kim.post("/api/v1/auth/login", json={"username": "kim", "password": "kim's long password"})
        # markdown reads any path on the server: not for users (answered like a missing type)
        assert kim.post("/api/v1/sources", json=body(notes_dir)).status_code == 404
        assert kim.get("/api/v1/sources/runbooks/settings").status_code == 404


def test_editing_shows_the_settings_but_never_the_secrets(
    client: TestClient, notes_dir: Path
) -> None:
    client.post("/api/v1/sources", json=body(notes_dir))
    response = client.get("/api/v1/sources/runbooks/settings")
    assert response.status_code == 200
    assert SECRET not in response.text
    edit = response.json()
    assert edit["type"] == "markdown"
    assert edit["settings"]["path"] == str(notes_dir)
    assert "webhook_secret" not in edit["settings"]
    assert edit["secrets_set"] == ["webhook_secret"]
    assert client.get("/api/v1/sources/unknown/settings").status_code == 404


def test_saving_an_edit_with_an_empty_secret_keeps_the_stored_one(
    client: TestClient, runtime: Runtime, notes_dir: Path
) -> None:
    client.post("/api/v1/sources", json=body(notes_dir))
    edited = body(notes_dir, webhook_secret="", link_template="http://git.example/rb/{path}")
    assert client.post("/api/v1/sources", json=edited).status_code == 200
    settings = runtime.saved.load()["runbooks"]["settings"]
    assert settings["webhook_secret"] == SECRET
    assert settings["link_template"] == "http://git.example/rb/{path}"
    renewed = body(notes_dir, webhook_secret="a-new-secret")
    client.post("/api/v1/sources", json=renewed)
    assert runtime.saved.load()["runbooks"]["settings"]["webhook_secret"] == "a-new-secret"


def test_secrets_stored_in_plain_text_by_older_versions_get_encrypted(tmp_path: Path) -> None:
    path = tmp_path / "sources.json"
    SavedSources(path).save("runbooks", "markdown", {"path": "/x", "webhook_secret": SECRET})
    assert SECRET in path.read_text()
    saved = SavedSources(path, SecretBox.generate())
    saved.encrypt_plain_secrets(lambda type_name: {"webhook_secret"})
    assert SECRET not in path.read_text()
    assert saved.load()["runbooks"]["settings"] == {"path": "/x", "webhook_secret": SECRET}


def test_a_secret_from_another_key_is_dropped_not_crashing(tmp_path: Path) -> None:
    path = tmp_path / "sources.json"
    SavedSources(path, SecretBox.generate()).save(
        "runbooks", "markdown", {"path": "/x", "webhook_secret": SECRET}, {"webhook_secret"}
    )
    assert SavedSources(path, SecretBox.generate()).load()["runbooks"]["settings"] == {"path": "/x"}


def test_the_key_file_is_created_once_with_mode_600(tmp_path: Path) -> None:
    box = SecretBox.for_data_dir(tmp_path)
    key = tmp_path / "secret.key"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    token = box.encrypt("x")
    assert SecretBox.for_data_dir(tmp_path).decrypt(token) == "x"
