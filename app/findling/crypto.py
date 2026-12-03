"""Encryption at rest for secrets Findling stores itself (tokens of saved sources).

The key comes from ``FINDLING_SECRET_KEY`` if set (keep it in ``.env``, away from
backups of the data folder), else from ``<data_dir>/secret.key``, created on first
use with mode 600. Losing the key only means entering the affected tokens again.
"""

import logging
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

log = logging.getLogger("findling.crypto")

ENV_KEY = "FINDLING_SECRET_KEY"


class SecretBox:
    """Encrypts and decrypts short strings (Fernet: AES-128-CBC with HMAC-SHA256)."""

    def __init__(self, key: bytes) -> None:
        self._fernet = Fernet(key)

    @classmethod
    def generate(cls) -> "SecretBox":
        return cls(Fernet.generate_key())

    @classmethod
    def for_data_dir(cls, data_dir: Path) -> "SecretBox":
        if env := os.environ.get(ENV_KEY):
            return cls(env.encode())
        path = data_dir / "secret.key"
        try:
            return cls(path.read_bytes().strip())
        except FileNotFoundError:
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        key = Fernet.generate_key()
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(handle, "wb") as file:
            file.write(key)
        log.info("created a key for stored secrets", extra={"path": str(path)})
        return cls(key)

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, token: str) -> str | None:
        """The plain value; None if the token was made with another key or is damaged."""
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken:
            return None
