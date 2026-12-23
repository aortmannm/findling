"""compose.yaml keeps every install's data where it was.

Replacing compose.yaml is how an install updates, so the folders it mounts are a
contract: moving one (or switching it to a named volume) makes Docker start the
new containers with empty storage and the install silently loses its accounts,
sources and index. docs/DEPLOY.md ("Upgrading") documents these paths.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

COMPOSE = Path(__file__).resolve().parents[2] / "compose.yaml"

# service -> {container path: host path with defaults resolved}
DATA_PATHS = {
    "seekloft": {"/data": "./data", "/config": "./config", "/connectors": "./connectors"},
    "data-permissions": {"/data": "./data"},
    "meilisearch": {"/meili_data": "./meili"},
    "ollama": {"/root/.ollama": "./ollama"},
}


def _with_defaults(value: str) -> str:
    """Resolve ${NAME:-default} as Compose does when NAME is unset."""
    while (resolved := re.sub(r"\$\{[A-Z0-9_]+:-([^${}]*)\}", r"\1", value)) != value:
        value = resolved  # innermost first: a default may itself be ${OLD_NAME:-default}
    return value


def _mounts(service: dict[str, Any]) -> dict[str, str]:
    mounts: dict[str, str] = {}
    for entry in service.get("volumes", []):
        assert isinstance(entry, str), f"use the short volume syntax: {entry!r}"
        source, target = _with_defaults(entry).split(":")[:2]
        mounts[target] = source
    return mounts


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(COMPOSE.read_text())
    return data


@pytest.mark.parametrize("service", sorted(DATA_PATHS))
def test_data_stays_in_the_documented_folders(compose: dict[str, Any], service: str) -> None:
    mounts = _mounts(compose["services"][service])
    for target, source in DATA_PATHS[service].items():
        assert mounts.get(target) == source, f"{service}: {target} must stay on {source}"


def test_default_install_runs_the_published_image(compose: dict[str, Any]) -> None:
    seekloft = compose["services"]["seekloft"]
    assert _with_defaults(seekloft["image"]) == "ghcr.io/aortmannm/seekloft:latest"
    assert "build" not in seekloft


def test_build_file_builds_this_checkout() -> None:
    override = yaml.safe_load(COMPOSE.with_name("compose.build.yaml").read_text())
    assert override["services"]["seekloft"] == {"build": ".", "image": "seekloft:local"}


def test_no_named_volumes(compose: dict[str, Any]) -> None:
    # A named volume's name depends on the project name, so a rename loses it.
    assert "volumes" not in compose


def test_meilisearch_keeps_its_resource_limits(compose: dict[str, Any]) -> None:
    env = compose["services"]["meilisearch"]["environment"]
    assert _with_defaults(env["MEILI_MAX_INDEXING_MEMORY"]) == "1GiB"
    assert _with_defaults(env["MEILI_MAX_INDEXING_THREADS"]) == "2"


def test_meilisearch_upgrades_its_index_after_an_image_bump(compose: dict[str, Any]) -> None:
    # Without it, a newer image refuses the old index and the whole stack stays down.
    assert compose["services"]["meilisearch"]["environment"]["MEILI_UPGRADE_DB"] == "true"


def test_app_waits_for_data_permissions(compose: dict[str, Any]) -> None:
    depends = compose["services"]["seekloft"]["depends_on"]
    assert depends["data-permissions"]["condition"] == "service_completed_successfully"
