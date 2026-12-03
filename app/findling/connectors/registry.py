"""Finds connector classes in three places, and keeps one broken connector from mattering.

1. In-tree modules in ``findling.connectors``.
2. Installed packages that register under the ``findling.connectors`` entry point.
3. The local ``connectors/`` folder (``connectors_dir``): single ``.py`` files and
   packages, loaded at start and on "reload". This is how an owner adds a connector
   without a pull request or a package. Local code runs with Findling's full rights.

Each module is imported on its own. A module that fails to import, or defines no
connector, becomes a :class:`LoadError` with file, line and message; everything
else keeps working.
"""

import importlib
import importlib.util
import inspect
import logging
import pkgutil
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import findling.connectors
from findling import plugins
from findling.errors import ConfigError
from findling.sdk.connector import Connector

log = logging.getLogger("findling.connectors")

ConnectorClass = type[Connector[Any]]
LOCAL_PACKAGE = "findling_local"  # local modules are imported as findling_local.<name>


@dataclass(frozen=True, slots=True)
class LoadError:
    origin: str  # module or file
    message: str  # "notes.py:12: NameError: name 'Itme' is not defined"


@dataclass
class Registry:
    types: dict[str, ConnectorClass] = field(default_factory=dict)
    origins: dict[str, str] = field(default_factory=dict)  # type name -> where it came from
    errors: list[LoadError] = field(default_factory=list)

    def get(self, name: str) -> ConnectorClass:
        if name in self.types:
            return self.types[name]
        broken = [e.message for e in self.errors if e.origin.rsplit("/", 1)[-1].startswith(name)]
        if broken:
            raise ConfigError(f"Connector {name!r} failed to load: {broken[0]}")
        known = ", ".join(sorted(self.types)) or "none"
        raise ConfigError(f"Unknown connector type {name!r}. Installed: {known}.")

    def _add(self, cls: ConnectorClass, origin: str) -> None:
        name = getattr(cls, "name", None)
        if not isinstance(name, str) or not name:
            self.errors.append(LoadError(origin, f"{cls.__name__} has no `name`"))
        elif name in self.types:
            self.errors.append(
                LoadError(origin, f"connector name {name!r} is taken by {self.origins[name]}")
            )
        else:
            self.types[name] = cls
            self.origins[name] = origin


def discover(local_dir: Path | None = None) -> Registry:
    registry = Registry()
    for mod in pkgutil.iter_modules(findling.connectors.__path__):
        if mod.name == "registry" or mod.name.startswith("_"):
            continue
        module_name = f"findling.connectors.{mod.name}"
        _from_module(registry, module_name, lambda m=module_name: importlib.import_module(m))
    for name, loader in plugins.entry_points_of("findling.connectors"):
        try:
            obj = loader()
        except Exception as exc:  # a broken package must not stop Findling
            registry.errors.append(LoadError(f"entry point {name}", _describe(exc)))
            continue
        if inspect.isclass(obj) and issubclass(obj, Connector):
            registry._add(obj, f"entry point {name}")
        else:
            registry.errors.append(LoadError(f"entry point {name}", "not a Connector subclass"))
    if local_dir is not None and local_dir.is_dir():
        _local(registry, local_dir)
    for error in registry.errors:
        log.error(
            "connector failed to load", extra={"origin": error.origin, "error": error.message}
        )
    return registry


def _local(registry: Registry, folder: Path) -> None:
    for name in [
        m for m in list(sys.modules) if m == LOCAL_PACKAGE or m.startswith(LOCAL_PACKAGE + ".")
    ]:
        del sys.modules[name]  # reload: forget the previous versions
    package = ModuleType(LOCAL_PACKAGE)
    package.__path__ = [str(folder)]
    sys.modules[LOCAL_PACKAGE] = package
    for entry in sorted(folder.iterdir()):
        if entry.name.startswith(("_", ".", "test_")):
            continue
        if entry.is_file() and entry.suffix == ".py":
            target = entry
        elif entry.is_dir() and (entry / "__init__.py").is_file():
            target = entry / "__init__.py"
        else:
            continue
        module_name = f"{LOCAL_PACKAGE}.{entry.stem if entry.is_file() else entry.name}"

        def load(path: Path = target, qualified: str = module_name) -> ModuleType:
            spec = importlib.util.spec_from_file_location(
                qualified,
                path,
                submodule_search_locations=[str(path.parent)]
                if path.name == "__init__.py"
                else None,
            )
            assert spec is not None
            assert spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            sys.modules[qualified] = module
            spec.loader.exec_module(module)
            return module

        _from_module(registry, f"{folder.name}/{entry.name}", load, local=True)


def _from_module(registry: Registry, origin: str, load: Any, *, local: bool = False) -> None:
    try:
        module = load()
    except Exception as exc:  # a broken module must not stop Findling
        registry.errors.append(LoadError(origin, _describe(exc)))
        return
    found = [
        obj
        for _, obj in inspect.getmembers(module, inspect.isclass)
        if issubclass(obj, Connector)
        and obj.__module__ == module.__name__
        and not inspect.isabstract(obj)
    ]
    if not found and local:
        registry.errors.append(LoadError(origin, "defines no Connector subclass"))
    for cls in found:
        registry._add(cls, origin)


def _describe(exc: BaseException) -> str:
    """``file.py:12: NameError: ...``, pointing at the deepest frame in user code."""
    frames = traceback.extract_tb(exc.__traceback__)
    if isinstance(exc, SyntaxError) and exc.filename:
        return f"{Path(exc.filename).name}:{exc.lineno}: SyntaxError: {exc.msg}"
    own = [f for f in frames if "importlib" not in f.filename] or frames
    where = f"{Path(own[-1].filename).name}:{own[-1].lineno}: " if own else ""
    return f"{where}{type(exc).__name__}: {exc}"


# -- compatibility helpers -----------------------------------------------------------------------


def connector_types(local_dir: Path | None = None) -> dict[str, ConnectorClass]:
    return discover(local_dir).types


def connector_type(name: str, local_dir: Path | None = None) -> ConnectorClass:
    return discover(local_dir).get(name)
