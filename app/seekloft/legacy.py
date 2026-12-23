"""Compatibility with installations from before a rename (Recallo → Findling → Seekloft).

An instance set up under an old name keeps working after an update:

- every ``FINDLING_*`` or ``RECALLO_*`` environment variable stands in for its
  ``SEEKLOFT_*`` twin when that one is not set (the newer old name wins);
- ``findling.toml``, else ``recallo.toml``, is read when there is no ``seekloft.toml``.

Each fallback is logged once as a deprecation warning, after logging is configured,
so the owner sees what to rename. Remove this module after a deprecation period
(see docs/DEPLOY.md, "Upgrading from Findling or Recallo").
"""

import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import logging
import os
import sys
from collections.abc import MutableMapping, Sequence
from types import ModuleType

#: Earlier names of the project, newest first.
OLD_NAMES = ("findling", "recallo")
OLD_PREFIXES = tuple(f"{name.upper()}_" for name in OLD_NAMES)
NEW_PREFIX = "SEEKLOFT_"
OLD_CONFIGS = tuple(f"{name}.toml" for name in OLD_NAMES)

log = logging.getLogger("seekloft.legacy")

_notes: list[str] = []
_seen: set[str] = set()


def adopt_env(environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Copy each old ``FINDLING_X``/``RECALLO_X`` to ``SEEKLOFT_X`` unless that is set;
    return the old names."""
    env = os.environ if environ is None else environ
    adopted = []
    for prefix in OLD_PREFIXES:
        for old in sorted(k for k in env if k.startswith(prefix)):
            new = NEW_PREFIX + old.removeprefix(prefix)
            if new not in env:
                env[new] = env[old]
                adopted.append(old)
            elif env[new] != env[old]:
                # e.g. the image sets SEEKLOFT_DATA_DIR and the owner's compose RECALLO_DATA_DIR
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


class _Alias(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, old: str) -> None:
        self.old = old

    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> importlib.machinery.ModuleSpec | None:
        if not fullname.startswith(self.old + "."):
            return None
        return importlib.util.spec_from_loader(fullname, self)

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> ModuleType:
        module = importlib.import_module("seekloft" + spec.name.removeprefix(self.old))
        spec.loader_state = module.__spec__
        return module

    def exec_module(self, module: ModuleType) -> None:
        # The import system stamped the alias spec onto the real module; put its own back.
        assert module.__spec__ is not None
        module.__spec__ = module.__spec__.loader_state


def alias_package(old: str) -> None:
    """Map every ``<old>.<module>`` to the very same ``seekloft.<module>`` object (not a
    copy, so classes and ``isinstance`` checks agree)."""
    if not any(isinstance(f, _Alias) and f.old == old for f in sys.meta_path):
        sys.meta_path.insert(0, _Alias(old))
