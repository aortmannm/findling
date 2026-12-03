"""`findling connector new` must produce a connector that passes the conformance suite."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import findling
from findling.errors import FindlingError
from findling.scaffold import new_connector

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A minimal copy of the repo layout, so the generated files run like in-tree ones."""
    shutil.copytree(Path(findling.__file__).parent, tmp_path / "app" / "findling")
    (tmp_path / "tests" / "fakes").mkdir(parents=True)
    (tmp_path / "tests" / "__init__.py").touch()
    (tmp_path / "tests" / "fakes" / "__init__.py").touch()
    return tmp_path


def run(args: list[str], root: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": f"{root / 'app'}{os.pathsep}{root}"}
    return subprocess.run(  # noqa: S603 - fixed arguments
        args, cwd=root, env=env, capture_output=True, text=True, check=False
    )


def test_scaffolded_connector_passes_conformance_lint_and_types(checkout: Path) -> None:
    created = new_connector("bookmarks", checkout)
    files = [str(p.relative_to(checkout)) for p in (created.connector, created.fake, created.test)]

    tests = run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], checkout)
    assert tests.returncode == 0, tests.stdout + tests.stderr
    assert "10 passed" in tests.stdout

    config = str(REPO / "pyproject.toml")
    lint = run([sys.executable, "-m", "ruff", "check", "--config", config, *files], checkout)
    assert lint.returncode == 0, lint.stdout
    types = run([sys.executable, "-m", "mypy", "--strict", "--no-incremental", *files], checkout)
    assert types.returncode == 0, types.stdout


def test_refuses_invalid_names(tmp_path: Path) -> None:
    for name in ("Bookmarks", "2fa", "class", "registry", "my-notes"):
        with pytest.raises(FindlingError, match="not a valid connector name"):
            new_connector(name, tmp_path)


def test_never_overwrites(checkout: Path) -> None:
    new_connector("bookmarks", checkout)
    with pytest.raises(FindlingError, match="Not overwriting"):
        new_connector("bookmarks", checkout)
