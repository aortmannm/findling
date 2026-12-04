"""One version for the whole project: pyproject.toml, strict SemVer (docs/RELEASING.md)."""

import json
import re
import tomllib
from pathlib import Path

import findling

ROOT = Path(__file__).resolve().parents[2]
SEMVER = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def project_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def test_the_version_is_plain_semver() -> None:
    assert SEMVER.fullmatch(project_version()), "MAJOR.MINOR.PATCH, no suffix"


def test_web_app_and_api_carry_the_project_version() -> None:
    web = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    assert web["version"] == project_version()
    # The API (OpenAPI info and /api/v1/health) reports findling.__version__.
    assert findling.__version__ == project_version(), "re-run `uv sync` after a bump"
