"""An installation from before a rename (Findling, Recallo) keeps working after an update."""

import importlib
import logging
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from seekloft import legacy, plugins
from seekloft.config import load_settings
from seekloft.index.meilisearch import MeilisearchIndex
from seekloft.runtime import Runtime
from seekloft.sdk import ConnectorConfig

both_names = pytest.mark.parametrize("old", ["findling", "recallo"])


@pytest.fixture
def old_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    # set, then delete: monkeypatch restores what adopt_env() adds to os.environ
    for name in ("SEEKLOFT_CONFIG", "SEEKLOFT_PORT", "FINDLING_PORT", "RECALLO_PORT"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    return tmp_path


@both_names
def test_old_environment_variables_still_apply_and_are_logged(
    old_install: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, old: str
) -> None:
    monkeypatch.setenv(f"{old.upper()}_PORT", "9001")
    assert load_settings().port == 9001
    with caplog.at_level(logging.WARNING):
        legacy.report()
    assert f"{old.upper()}_PORT" in caplog.text
    assert "rename them to SEEKLOFT_*" in caplog.text


def test_the_newest_name_wins() -> None:
    env = {
        "RECALLO_PORT": "9001",
        "FINDLING_PORT": "9002",
        "SEEKLOFT_PORT": "9003",
        "RECALLO_HOST": "192.0.2.1",
        "FINDLING_HOST": "192.0.2.2",
    }
    assert legacy.adopt_env(env) == ["FINDLING_HOST"]
    assert env["SEEKLOFT_PORT"] == "9003"
    assert env["SEEKLOFT_HOST"] == "192.0.2.2"
    legacy.report()  # drop the notes of this test


def test_an_old_variable_shadowed_by_a_new_one_is_reported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    legacy.adopt_env({"FINDLING_DATA_DIR": "/srv/data", "SEEKLOFT_DATA_DIR": "/data"})
    with caplog.at_level(logging.WARNING):
        legacy.report()
    assert "FINDLING_DATA_DIR is ignored because SEEKLOFT_DATA_DIR is set" in caplog.text


def test_old_config_files_are_read_when_there_is_no_newer_one(
    old_install: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for name, port in (("recallo", 9003), ("findling", 9004), ("seekloft", 9005)):
        (old_install / f"{name}.toml").write_text(f"port = {port}\n")
        assert load_settings().port == port
    with caplog.at_level(logging.WARNING):
        legacy.report()
    assert "Reading findling.toml: rename it to seekloft.toml" in caplog.text


@both_names
def test_old_session_cookie_and_csrf_header_are_accepted(client: TestClient, old: str) -> None:
    session = client.cookies.get("seekloft_session")
    client.cookies.clear()
    client.cookies.set(f"{old}_session", session or "")
    response = client.post(
        "/api/v1/auth/tokens",
        json={"name": "x", "scopes": ["search"]},
        headers={"X-Seekloft-CSRF": "", f"X-{old.capitalize()}-CSRF": "1"},
    )
    assert response.status_code == 200


@both_names
def test_webhooks_accept_the_old_secret_header(
    client: TestClient, runtime: Runtime, old: str
) -> None:
    runtime.connectors["notes"].config = ConnectorConfig(webhook_secret="hook-secret")
    response = client.post(
        "/api/v1/hooks/notes", json={}, headers={f"X-{old.capitalize()}-Secret": "hook-secret"}
    )
    assert "no webhook support" in response.json()["error"]["message"]  # past the secret check


@pytest.mark.parametrize(
    ("existing", "expected"),
    [
        ({"recallo"}, "recallo"),
        ({"findling"}, "findling"),
        ({"recallo", "findling"}, "findling"),
        ({"recallo", "findling", "seekloft"}, "seekloft"),
        (set(), "seekloft"),
    ],
)
def test_an_index_from_before_the_rename_is_kept(existing: set[str], expected: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        uid = request.url.path.removeprefix("/indexes/")
        return httpx.Response(200 if uid in existing else 404, json={})

    config = MeilisearchIndex.Config(url="http://meili.test")
    index = MeilisearchIndex(config, transport=httpx.MockTransport(handler))
    assert index._uid == expected


@both_names
def test_old_imports_give_the_same_objects(old: str) -> None:
    sys.modules.pop(old, None)
    with pytest.deprecated_call():
        importlib.import_module(old)
    old_sdk = importlib.import_module(f"{old}.sdk")

    from seekloft.sdk import Connector

    assert old_sdk.Connector is Connector
    assert importlib.import_module("seekloft.sdk").__spec__.name == "seekloft.sdk"  # type: ignore[union-attr]


def test_plugins_registered_under_the_old_groups_are_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def entry_points(group: str) -> list[object]:
        asked.append(group)
        return []

    monkeypatch.setattr(plugins, "entry_points", entry_points)
    plugins.entry_points_of("seekloft.connectors")
    assert asked == ["seekloft.connectors", "findling.connectors", "recallo.connectors"]
