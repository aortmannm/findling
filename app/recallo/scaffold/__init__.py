"""``recallo connector new <name>``: everything a new in-tree connector needs."""

import keyword
import re
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from string import Template

from recallo.errors import RecalloError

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
    """Create the module, fake, tests and docs page for connector ``name`` under ``root``."""
    if not _NAME.fullmatch(name) or keyword.iskeyword(name) or name == "registry":
        raise RecalloError(f"{name!r} is not a valid connector name: use a-z, 0-9 and _.")
    out = Scaffolded(
        connector=root / "app" / "recallo" / "connectors" / f"{name}.py",
        fake=root / "tests" / "fakes" / f"{name}.py",
        test=root / "tests" / "connectors" / f"test_{name}.py",
        doc=root / "docs" / "connectors" / f"{name}.md",
    )
    existing = [str(p) for p in out.paths() if p.exists()]
    if existing:
        raise RecalloError(f"Not overwriting existing files: {', '.join(existing)}")
    values = {"name": name, "Name": name.title().replace("_", ""), "NAME": name.upper()}
    templates = files("recallo.scaffold") / "templates"
    for path, template in zip(out.paths(), _TEMPLATES, strict=True):
        path.parent.mkdir(parents=True, exist_ok=True)
        text = (templates / template).read_text(encoding="utf-8")
        path.write_text(Template(text).substitute(values), encoding="utf-8")
    (out.test.parent / "__init__.py").touch()
    return out
