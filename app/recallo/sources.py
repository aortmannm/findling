"""Sources saved from the setup page, next to the ones in ``recallo.toml``.

The setup page can test a connection and save it, so nobody has to edit files or
handle tokens on the command line. Saved sources live in ``<data_dir>/sources.json``,
written atomically with mode 600: secrets in it are readable only on the server,
and the API never returns them. ``recallo.toml`` wins when both define a name.
"""

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any


class SavedSources:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> dict[str, dict[str, Any]]:
        """``{source: {"type": ..., "settings": {...}}}``; empty if nothing is saved."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return {str(k): v for k, v in data.items() if isinstance(v, dict)}

    def save(self, source: str, type_name: str, settings: dict[str, Any]) -> None:
        with self._lock:
            data = self.load()
            data[source] = {"type": type_name, "settings": settings}
            self._write(data)

    def remove(self, source: str) -> bool:
        with self._lock:
            data = self.load()
            if source not in data:
                return False
            del data[source]
            self._write(data)
            return True

    def _write(self, data: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".sources-")
        try:
            os.fchmod(handle, 0o600)
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(data, file, indent=2, ensure_ascii=False)
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
