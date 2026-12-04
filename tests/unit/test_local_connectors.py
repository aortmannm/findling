"""Your own connectors in the local folder: loading, broken files, reload, on/off, tests."""

import os
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from findling.config import ConnectorSection
from findling.connectors.registry import discover
from findling.runtime import Runtime
from findling.scaffold import new_local_connector
from findling.scheduler import Scheduler

GOOD = """
from collections.abc import Iterator
from datetime import UTC, datetime

from findling.sdk import ConnectorConfig, Item, SnapshotConnector


class ShelfConnector(SnapshotConnector[ConnectorConfig]):
    name = "shelf"
    Config = ConnectorConfig

    def snapshot(self) -> Iterator[Item]:
        yield Item(
            id="1",
            kind="book",
            title="{title}",
            text="",
            url="http://shelf.example/1",
            updated=datetime(2026, 1, 1, tzinfo=UTC),
        )
"""


def write(folder: Path, name: str, text: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text)


def test_local_files_and_packages_are_loaded(tmp_path: Path) -> None:
    write(tmp_path, "shelf.py", GOOD.replace("{title}", "Dune"))
    package = tmp_path / "boxes"
    write(
        package,
        "__init__.py",
        GOOD.replace('"shelf"', '"boxes"').replace("ShelfConnector", "Boxes"),
    )
    registry = discover(tmp_path)
    assert {"shelf", "boxes"} <= set(registry.types)
    assert registry.origins["shelf"].endswith("shelf.py")
    assert registry.errors == []


def test_a_broken_file_is_reported_and_the_rest_still_loads(tmp_path: Path) -> None:
    write(tmp_path, "shelf.py", GOOD.replace("{title}", "Dune"))
    write(tmp_path, "typo.py", "from findling.sdk import Itme\n")
    write(tmp_path, "syntax.py", "def broken(:\n")
    write(tmp_path, "empty.py", "X = 1\n")
    write(tmp_path, "paperless.py", GOOD.replace('"shelf"', '"paperless"'))  # name taken
    registry = discover(tmp_path)
    assert "shelf" in registry.types
    messages = {e.origin.rsplit("/", 1)[-1]: e.message for e in registry.errors}
    assert "ImportError" in messages["typo.py"]
    assert messages["syntax.py"].startswith("syntax.py:1: SyntaxError")
    assert messages["empty.py"] == "defines no Connector subclass"
    assert "taken by" in messages["paperless.py"]


def test_tests_and_hidden_files_are_not_loaded(tmp_path: Path) -> None:
    write(tmp_path / "tests", "test_shelf.py", "raise SystemExit('must not run')\n")
    write(tmp_path, "_draft.py", "raise SystemExit('must not run')\n")
    assert discover(tmp_path).errors == []


def test_reload_picks_up_an_edited_connector(runtime: Runtime, tmp_path: Path) -> None:
    runtime.settings.connectors_dir = tmp_path
    runtime.settings.connectors = {"books": _section("shelf")}
    write(tmp_path, "shelf.py", "this is not python\n")
    runtime.reload_connectors()
    assert "failed to load" in runtime.source_errors["books"]
    write(tmp_path, "shelf.py", GOOD.replace("{title}", "Dune"))
    runtime.reload_connectors()
    assert "books" in runtime.connectors
    assert runtime.source_errors == {}


def test_disabled_sources_are_not_synced(runtime: Runtime, client: TestClient) -> None:
    runtime.settings.connectors = {"notes": _section("list")}
    runtime.engine.pipeline.prepare()
    response = client.post("/api/v1/sources/notes/enabled", json={"enabled": False})
    assert response.status_code == 200
    assert response.json()["sources"][0]["enabled"] is False
    scheduler = Scheduler(runtime, clock=lambda: 0.0)
    scheduler.run_due()
    assert "notes" not in runtime.last_reports
    client.post("/api/v1/sources/notes/enabled", json={"enabled": True})
    scheduler.run_due()  # syncs run in the background
    deadline = time.monotonic() + 5
    while "notes" not in runtime.last_reports and time.monotonic() < deadline:
        time.sleep(0.01)
    assert runtime.last_reports["notes"].ok


def test_status_and_reload_show_load_errors(
    runtime: Runtime, client: TestClient, tmp_path: Path
) -> None:
    runtime.settings.connectors_dir = tmp_path
    write(tmp_path, "typo.py", "import nonexistent_module\n")
    body = client.post("/api/v1/connectors/reload").json()
    [error] = body["load_errors"]
    assert error["origin"].endswith("typo.py")
    assert "ModuleNotFoundError" in error["message"]


def test_switching_sources_is_for_those_who_manage_them(
    runtime: Runtime, client: TestClient
) -> None:
    runtime.settings.connectors = {"notes": _section("list")}
    client.post("/api/v1/admin/users", json={"username": "kim", "password": "kim's long password"})
    with TestClient(client.app, headers={"X-Findling-CSRF": "1"}) as kim:
        kim.post("/api/v1/auth/login", json={"username": "kim", "password": "kim's long password"})
        assert kim.post("/api/v1/sources/notes/enabled", json={"enabled": False}).status_code == 404
        assert kim.post("/api/v1/connectors/reload").status_code == 403


def test_scaffolded_local_connector_passes_its_tests(tmp_path: Path) -> None:
    """`findling connector new --local` then `findling connector test`, like in the container."""
    new_local_connector("bookmarks", tmp_path)
    assert discover(tmp_path).types["bookmarks"].__name__ == "BookmarksConnector"
    env = {
        **os.environ,
        "FINDLING_CONNECTORS_DIR": str(tmp_path),
        "FINDLING_CONFIG": str(tmp_path / "none.toml"),
    }
    (tmp_path / "none.toml").write_text("")
    result = subprocess.run(
        [sys.executable, "-m", "findling.cli", "connector", "test", "bookmarks"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "10 passed" in result.stdout


def _section(type_name: str) -> ConnectorSection:
    return ConnectorSection(type=type_name)
