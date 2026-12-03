"""A folder of Markdown files on the Findling host: runbooks, notes, a wiki checkout.

Each file is one item. The title is the first ``# heading`` (or the file name),
and the deep link comes from ``link_template``, because a file on the server is
not something a phone can open: point it at wherever the folder is browsable,
such as a Git web UI or a Nextcloud share.
"""

import fnmatch
import re
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from pydantic import Field, field_validator

from findling.health import Health
from findling.sdk import ConnectorConfig, Item, Original, SnapshotConnector

_HEADING = re.compile(r"^#\s+(.+?)\s*#*\s*$", re.MULTILINE)
_FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)
_FRONT_MATTER_DATE = re.compile(r"^date:\s*[\"']?([0-9][0-9T:.+\- Z]*?)[\"']?\s*$", re.MULTILINE)


class MarkdownConfig(ConnectorConfig):
    path: Path = Field(description="Folder to index (inside the container: a mounted volume).")
    link_template: str = Field(
        description="Deep link for a file; {path} is its URL-encoded path relative to the "
        "folder, e.g. 'https://git.example/me/notes/src/branch/main/{path}'.",
    )
    patterns: list[str] = Field(default_factory=lambda: ["*.md", "*.markdown"])
    exclude: list[str] = Field(default_factory=lambda: [".git/*", "node_modules/*"])

    @field_validator("link_template")
    @classmethod
    def _has_placeholder(cls, value: str) -> str:
        if "{path}" not in value or not value.startswith(("http://", "https://")):
            raise ValueError("must be an http(s) URL containing {path}")
        return value


class MarkdownConnector(SnapshotConnector[MarkdownConfig]):
    name = "markdown"
    title = "Markdown notes"
    Config = MarkdownConfig

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cache: dict[str, tuple[float, int, Item]] = {}

    def snapshot(self) -> Iterator[Item]:
        root = self.config.path
        for file in sorted(root.rglob("*")):
            rel = file.relative_to(root).as_posix()
            if not file.is_file() or not self._wanted(rel):
                continue
            stat = file.stat()
            cached = self._cache.get(rel)
            if cached and cached[:2] == (stat.st_mtime, stat.st_size):
                yield cached[2]
                continue
            item = self._item(file, rel, stat.st_mtime)
            self._cache[rel] = (stat.st_mtime, stat.st_size, item)
            yield item

    has_originals = True

    def original(self, item_id: str, extra: Mapping[str, Any]) -> Original:
        root = self.config.path.resolve()
        file = (root / item_id).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            raise ValueError(f"{item_id} is not a file in {root}")
        return Original(file.read_bytes(), "text/markdown; charset=utf-8", file.name)

    def health(self) -> Health:
        if not self.config.path.is_dir():
            return Health.failing(f"{self.config.path} is not a folder (is the volume mounted?)")
        return Health.healthy()

    def _wanted(self, rel: str) -> bool:
        name = rel.rsplit("/", 1)[-1]
        if any(fnmatch.fnmatch(rel, pattern) for pattern in self.config.exclude):
            return False
        return any(fnmatch.fnmatch(name, pattern) for pattern in self.config.patterns)

    def _item(self, file: Path, rel: str, mtime: float) -> Item:
        raw = file.read_text(encoding="utf-8", errors="replace")
        front = _FRONT_MATTER.match(raw)
        text = raw[front.end() :] if front else raw
        heading = _HEADING.search(text)
        folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
        return Item(
            id=rel,
            kind="note",
            title=heading.group(1) if heading else file.stem,
            text=text,
            url=self.config.link_template.format(path=quote(rel)),
            updated=datetime.fromtimestamp(mtime, UTC),
            tags=[folder] if folder else [],
            extra={"path": rel},
            date=_front_matter_date(front.group(0)) if front else None,
        )


def _front_matter_date(front_matter: str) -> datetime | None:
    """``date:`` from YAML front matter (Hugo, Jekyll, Obsidian), if it is a date."""
    match = _FRONT_MATTER_DATE.search(front_matter)
    if not match:
        return None
    try:
        when = datetime.fromisoformat(match.group(1).strip().replace(" ", "T", 1))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)
