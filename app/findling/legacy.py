"""Compatibility with installations from before the rename (Recallo → Findling).

An instance set up under the old name keeps working after an update:

- every ``RECALLO_*`` environment variable stands in for its ``FINDLING_*`` twin
  when that one is not set;
- ``recallo.toml`` is read when there is no ``findling.toml``.

Each fallback is logged once as a deprecation warning, after logging is configured,
so the owner sees what to rename. Remove this module after a deprecation period
(see docs/DEPLOY.md, "Upgrading from Recallo").
"""

import logging
import os
from collections.abc import MutableMapping

OLD_PREFIX = "RECALLO_"
NEW_PREFIX = "FINDLING_"
OLD_CONFIG = "recallo.toml"

log = logging.getLogger("findling.legacy")

_notes: list[str] = []
_seen: set[str] = set()


def adopt_env(environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Copy each ``RECALLO_X`` to ``FINDLING_X`` unless that is set; return the old names."""
    env = os.environ if environ is None else environ
    adopted = []
    for old in sorted(k for k in env if k.startswith(OLD_PREFIX)):
        new = NEW_PREFIX + old.removeprefix(OLD_PREFIX)
        if new not in env:
            env[new] = env[old]
            adopted.append(old)
        elif env[new] != env[old]:
            # e.g. the image sets FINDLING_DATA_DIR and the owner's compose RECALLO_DATA_DIR
            note(f"{old} is ignored because {new} is set; rename {old} to {new}.")
    if adopted:
        note(
            f"Deprecated environment variables {', '.join(adopted)}: rename them to "
            f"{NEW_PREFIX}*. The old names stop working in a future release."
        )
    return adopted


def note(message: str) -> None:
    """Remember a deprecation, to be logged once by :func:`report`."""
    if message not in _seen:
        _seen.add(message)
        _notes.append(message)


def report() -> None:
    """Log the remembered deprecations (once each)."""
    while _notes:
        log.warning(_notes.pop(0))
