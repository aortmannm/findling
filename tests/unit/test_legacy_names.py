"""An installation from before the rename (Recallo) keeps working after an update."""

import importlib
import logging
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from findling import legacy
from findling.config import load_settings
from findling.index.meilisearch import MeilisearchIndex
from findling.runtime import Runtime
from findling.sdk import ConnectorConfig


@pytest.fixture
def old_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    # set, then delete: monkeypatch restores what adopt_env() adds to os.environ
    for name in ("FINDLING_CONFIG", "FINDLING_PORT", "RECALLO_PORT"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    return tmp_path


def test_old_environment_variables_still_apply_and_are_logged(
    old_install: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("RECALLO_PORT", "9001")
    assert load_settings().port == 9001
    with caplog.at_level(logging.WARNING):
        legacy.report()
    assert "RECALLO_PORT" in caplog.text
    assert "rename them to FINDLING_*" in caplog.text


def test_the_new_name_wins_over_the_old_one() -> None:
    env = {"RECALLO_PORT": "9001", "FINDLING_PORT": "9002", "RECALLO_HOST": "192.0.2.1"}
    assert legacy.adopt_env(env) == ["RECALLO_HOST"]
    assert env["FINDLING_PORT"] == "9002"
    assert env["FINDLING_HOST"] == "192.0.2.1"
    legacy.report()  # drop the notes of this test


def test_an_old_variable_shadowed_by_a_new_one_is_reported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    legacy.adopt_env({"RECALLO_DATA_DIR": "/srv/data", "FINDLING_DATA_DIR": "/data"})
    with caplog.at_level(logging.WARNING):
        legacy.report()
    assert "RECALLO_DATA_DIR is ignored because FINDLING_DATA_DIR is set" in caplog.text


def test_old_config_file_is_read_when_there_is_no_new_one(
    old_install: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (old_install / "recallo.toml").write_text("port = 9003\n")
    assert load_settings().port == 9003
    (old_install / "findling.toml").write_text("port = 9004\n")
    assert load_settings().port == 9004
    with caplog.at_level(logging.WARNING):
        legacy.report()
    assert "rename it to findling.toml" in caplog.text


def test_old_session_cookie_and_csrf_header_are_accepted(client: TestClient) -> None:
    session = client.cookies.get("findling_session")
    client.cookies.clear()
    client.cookies.set("recallo_session", session or "")
    response = client.post(
        "/api/v1/auth/tokens",
        json={"name": "x", "scopes": ["search"]},
        headers={"X-Findling-CSRF": "", "X-Recallo-CSRF": "1"},
    )
    assert response.status_code == 200


def test_webhooks_accept_the_old_secret_header(client: TestClient, runtime: Runtime) -> None:
    runtime.connectors["notes"].config = ConnectorConfig(webhook_secret="hook-secret")
    response = client.post(
        "/api/v1/hooks/notes", json={}, headers={"X-Recallo-Secret": "hook-secret"}
    )
    assert "no webhook support" in response.json()["error"]["message"]  # past the secret check


@pytest.mark.parametrize(
    ("existing", "expected"),
    [({"recallo"}, "recallo"), ({"recallo", "findling"}, "findling"), (set(), "findling")],
)
def test_an_index_from_before_the_rename_is_kept(existing: set[str], expected: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        uid = request.url.path.removeprefix("/indexes/")
        return httpx.Response(200 if uid in existing else 404, json={})

    config = MeilisearchIndex.Config(url="http://meili.test")
    index = MeilisearchIndex(config, transport=httpx.MockTransport(handler))
    assert index._uid == expected


def test_old_imports_give_the_same_objects() -> None:
    sys.modules.pop("recallo", None)
    with pytest.deprecated_call():
        importlib.import_module("recallo")
    from recallo.sdk import Connector as OldConnector  # type: ignore[import-untyped]

    from findling.sdk import Connector

    assert OldConnector is Connector
    assert importlib.import_module("findling.sdk").__spec__.name == "findling.sdk"  # type: ignore[union-attr]
