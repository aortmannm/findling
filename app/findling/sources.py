"""Sources saved from the setup page, next to the ones in ``findling.toml``.

The setup page can test a connection and save it, so nobody has to edit files or
handle tokens on the command line. Saved sources live in ``<data_dir>/sources.json``,
written atomically with mode 600. Secret settings in it are encrypted with the
server's key (:mod:`findling.crypto`) and the API never returns them.
``findling.toml`` wins when both define a name.
"""

import json
import logging
import os
import tempfile
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from findling.crypto import SecretBox

log = logging.getLogger("findling.sources")

_ENCRYPTED = "$encrypted"


class SavedSources:
    def __init__(self, path: Path, box: SecretBox | None = None) -> None:
        self.path = path
        self._box = box
        self._lock = threading.Lock()

    def load(self) -> dict[str, dict[str, Any]]:
        """``{source: {"type": ..., "settings": {...}}}`` with secrets decrypted."""
        return {
            source: {**entry, "settings": self._open(source, entry.get("settings", {}))}
            for source, entry in self._read().items()
        }

    def save(
        self,
        source: str,
        type_name: str,
        settings: dict[str, Any],
        secrets: Iterable[str] = (),
    ) -> None:
        """Store a source; the settings named in ``secrets`` are encrypted."""
        with self._lock:
            data = self._read()
            data[source] = {"type": type_name, "settings": self._seal(settings, set(secrets))}
            self._write(data)

    def encrypt_plain_secrets(self, secrets_of: Callable[[str], set[str]]) -> None:
        """Encrypt secrets that an older version stored as plain text."""
        if self._box is None:
            return
        with self._lock:
            data = self._read()
            changed = False
            for source, entry in data.items():
                settings = entry.get("settings", {})
                try:
                    secret_keys = secrets_of(str(entry.get("type", source)))
                except Exception:  # connector not loaded: leave it as it is
                    log.warning("can't encrypt a source's secrets yet", extra={"source": source})
                    continue
                if any(isinstance(settings.get(k), str) and settings[k] for k in secret_keys):
                    entry["settings"] = self._seal(self._open(source, settings), secret_keys)
                    changed = True
            if changed:
                self._write(data)

    def remove(self, source: str) -> bool:
        with self._lock:
            data = self._read()
            if source not in data:
                return False
            del data[source]
            self._write(data)
            return True

    def _seal(self, settings: dict[str, Any], secrets: set[str]) -> dict[str, Any]:
        if self._box is None:
            return dict(settings)
        box = self._box
        return {
            key: {_ENCRYPTED: box.encrypt(value)}
            if key in secrets and isinstance(value, str) and value
            else value
            for key, value in settings.items()
        }

    def _open(self, source: str, settings: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in settings.items():
            if isinstance(value, dict) and _ENCRYPTED in value:
                plain = self._box.decrypt(str(value[_ENCRYPTED])) if self._box else None
                if plain is None:
                    log.warning(
                        "a stored secret can't be decrypted (other key?); enter it again",
                        extra={"source": source, "setting": key},
                    )
                    continue
                out[key] = plain
            else:
                out[key] = value
        return out

    def _read(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return {str(k): v for k, v in data.items() if isinstance(v, dict)}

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
