"""``findling connector new <name>``: everything a new in-tree connector needs."""

import keyword
import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from string import Template

from findling.errors import FindlingError

_NAME = re.compile(r"[a-z][a-z0-9_]*")


@dataclass(frozen=True)
class Scaffolded:
    connector: Path
    fake: Path
    test: Path
    doc: Path

    def paths(self) -> list[Path]:
        return [self.connector, self.fake, self.test, self.doc]


_TEMPLATES = ["connector.py.tmpl", "fake.py.tmpl", "test.py.tmpl", "doc.md.tmpl"]


def new_connector(name: str, root: Path) -> Scaffolded:
    """Create the module, fake, tests and docs page for an in-tree connector under ``root``."""
    _check(name)
    out = Scaffolded(
        connector=root / "app" / "findling" / "connectors" / f"{name}.py",
        fake=root / "tests" / "fakes" / f"{name}.py",
        test=root / "tests" / "connectors" / f"test_{name}.py",
        doc=root / "docs" / "connectors" / f"{name}.md",
    )
    _write(
        out, name, connector_module=f"findling.connectors.{name}", fake_module=f"tests.fakes.{name}"
    )
    (out.test.parent / "__init__.py").touch()
    return out


def new_local_connector(name: str, folder: Path) -> Scaffolded:
    """Create a connector in the local ``connectors/`` folder, with its fake and tests.

    Layout: ``<folder>/<name>.py``, ``<folder>/tests/fake_<name>.py``,
    ``<folder>/tests/test_<name>.py`` and ``<folder>/tests/<name>.md`` (notes).
    """
    _check(name)
    out = Scaffolded(
        connector=folder / f"{name}.py",
        fake=folder / "tests" / f"fake_{name}.py",
        test=folder / "tests" / f"test_{name}.py",
        doc=folder / "tests" / f"{name}.md",
    )
    _write(out, name, connector_module=name, fake_module=f"fake_{name}")
    return out


def _check(name: str) -> None:
    if not _NAME.fullmatch(name) or keyword.iskeyword(name) or name in ("registry", "tests"):
        raise FindlingError(f"{name!r} is not a valid connector name: use a-z, 0-9 and _.")


def _write(out: Scaffolded, name: str, *, connector_module: str, fake_module: str) -> None:
    existing = [str(p) for p in out.paths() if p.exists()]
    if existing:
        raise FindlingError(f"Not overwriting existing files: {', '.join(existing)}")
    values = {
        "name": name,
        "Name": name.title().replace("_", ""),
        "NAME": name.upper(),
        "connector_module": connector_module,
        "fake_module": fake_module,
    }
    templates = files("findling.scaffold") / "templates"
    for path, template in zip(out.paths(), _TEMPLATES, strict=True):
        path.parent.mkdir(parents=True, exist_ok=True)
        text = (templates / template).read_text(encoding="utf-8")
        path.write_text(Template(text).substitute(values), encoding="utf-8")
