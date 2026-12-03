"""Deprecated: Recallo is now called Findling.

Connectors written before the rename import ``recallo.sdk`` and friends. This package
maps every ``recallo.<module>`` to the very same ``findling.<module>`` object (not a
copy, so classes and ``isinstance`` checks agree), with a deprecation warning. It goes
away after a deprecation period; change such imports to ``findling``.
"""

import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import sys
import warnings
from collections.abc import Sequence
from types import ModuleType

warnings.warn(
    "The 'recallo' package is now called 'findling'; change 'import recallo…' to "
    "'import findling…'. The old name will go.",
    DeprecationWarning,
    stacklevel=2,
)


class _Alias(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> importlib.machinery.ModuleSpec | None:
        if not fullname.startswith(__name__ + "."):
            return None
        return importlib.util.spec_from_loader(fullname, self)

    def create_module(self, spec: importlib.machinery.ModuleSpec) -> ModuleType:
        module = importlib.import_module("findling" + spec.name.removeprefix(__name__))
        spec.loader_state = module.__spec__
        return module

    def exec_module(self, module: ModuleType) -> None:
        # The import system stamped the alias spec onto the real module; put its own back.
        assert module.__spec__ is not None
        module.__spec__ = module.__spec__.loader_state


sys.meta_path.insert(0, _Alias())
