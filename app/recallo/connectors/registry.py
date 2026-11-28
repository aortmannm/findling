"""Finds connector classes: in-tree modules plus the ``recallo.connectors`` entry point."""

import importlib
import inspect
import pkgutil

import recallo.connectors
from recallo import plugins
from recallo.errors import ConfigError
from recallo.sdk.connector import Connector

AnyConnector = type[Connector]  # type: ignore[type-arg]


def _in_tree() -> dict[str, AnyConnector]:
    found: dict[str, AnyConnector] = {}
    for mod in pkgutil.iter_modules(recallo.connectors.__path__):
        if mod.name == "registry" or mod.name.startswith("_"):
            continue
        module = importlib.import_module(f"recallo.connectors.{mod.name}")
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, Connector)
                and obj.__module__ == module.__name__
                and not inspect.isabstract(obj)
            ):
                found[obj.name] = obj
    return found


def connector_types() -> dict[str, AnyConnector]:
    types = _in_tree()
    for name, obj in plugins.available("recallo.connectors").items():
        if not (inspect.isclass(obj) and issubclass(obj, Connector)):
            raise ConfigError(f"Entry point recallo.connectors:{name} is not a Connector subclass.")
        types.setdefault(name, obj)
    return types


def connector_type(name: str) -> AnyConnector:
    types = connector_types()
    if name not in types:
        known = ", ".join(sorted(types)) or "none"
        raise ConfigError(f"Unknown connector type {name!r}. Installed: {known}.")
    return types[name]
