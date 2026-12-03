"""Text extraction from files, through pluggable extractors.

Extractors are tried in descending ``priority``; the first that handles the file
and returns non-empty text wins. So a scanned PDF without a text layer falls
through from the built-in PDF extractor to Tika (with OCR), if Tika is enabled.
"""

import logging
import mimetypes
from collections.abc import Iterable, Mapping
from typing import Any, ClassVar, Protocol

from findling import plugins

log = logging.getLogger("findling.extract")


class Extractor(Protocol):
    name: ClassVar[str]
    priority: ClassVar[int]

    def handles(self, mime: str) -> bool: ...

    def extract(self, data: bytes, *, mime: str) -> str: ...


def guess_mime(filename: str | None, mime: str | None) -> str:
    if mime:
        return mime.split(";")[0].strip().lower()
    guessed = mimetypes.guess_type(filename or "")[0]
    if guessed:
        return guessed
    if filename and filename.lower().endswith((".md", ".markdown")):
        return "text/markdown"
    return "application/octet-stream"


class Extractors:
    def __init__(self, extractors: Iterable[Extractor]) -> None:
        self._chain = sorted(extractors, key=lambda e: -e.priority)

    @classmethod
    def builtin(cls) -> "Extractors":
        """The extractors that need no configuration (no Tika)."""
        return cls.from_config({})

    @classmethod
    def from_config(cls, config: Mapping[str, Mapping[str, Any]]) -> "Extractors":
        """Load every installed extractor; ``config[name]`` holds its options.

        An extractor whose Config has a required field (Tika's ``url``) is skipped
        unless it is configured.
        """
        chain = []
        for name, plugin in plugins.available("findling.extractors").items():
            options = config.get(name)
            if options is None and any(
                f.is_required() for f in plugin.Config.model_fields.values()
            ):
                continue
            chain.append(
                plugins.instantiate(plugin, dict(options or {}), section=f"extractors.{name}")
            )
        return cls(chain)

    def extract(self, data: bytes, *, filename: str | None = None, mime: str | None = None) -> str:
        kind = guess_mime(filename, mime)
        for extractor in self._chain:
            if not extractor.handles(kind):
                continue
            try:
                text = extractor.extract(data, mime=kind)
            except Exception:
                log.warning(
                    "extractor failed",
                    exc_info=True,
                    extra={"extractor": extractor.name, "file": filename},
                )
                continue
            if text.strip():
                return text
        return ""
