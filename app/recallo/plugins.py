"""Plugin discovery.

Every extension point is a Python entry-point group. Built-in plugins are registered
in Recallo's own ``pyproject.toml`` exactly like third-party ones, so the core never
imports a specific implementation by name.

A plugin is a class with a nested Pydantic ``Config`` model and an ``__init__`` that
takes an instance of it. :func:`instantiate` validates the user's settings against
that model, so every plugin gets config validation and readable errors for free.
"""

from importlib.metadata import entry_points
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ValidationError

from recallo.errors import ConfigError

Group = Literal[
    "recallo.connectors",
    "recallo.extractors",
    "recallo.embedders",
    "recallo.index",
    "recallo.answerers",
]


class Plugin(Protocol):
    Config: type[BaseModel]

    def __init__(self, config: Any) -> None: ...


def available(group: Group) -> dict[str, Any]:
    """Map plugin name to the loaded object for every installed plugin in ``group``."""
    return {ep.name: ep.load() for ep in entry_points(group=group)}


def load(group: Group, name: str) -> Any:
    found = entry_points(group=group, name=name)
    if not found:
        names = ", ".join(sorted(ep.name for ep in entry_points(group=group))) or "none"
        kind = group.removeprefix("recallo.")
        raise ConfigError(f"Unknown {kind} plugin {name!r}. Installed: {names}.")
    return next(iter(found)).load()


def validate_config(model: type[BaseModel], raw: dict[str, Any], *, section: str) -> Any:
    """Validate ``raw`` against ``model`` and turn errors into a :class:`ConfigError`."""
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError.from_validation(exc, section=section) from None


def instantiate(cls: type[Plugin], raw: dict[str, Any], *, section: str) -> Any:
    return cls(validate_config(cls.Config, raw, section=section))


def entry_points_of(group: Group) -> list[tuple[str, Any]]:
    """``(name, load)`` for each installed plugin, without loading any yet."""
    return [(ep.name, ep.load) for ep in entry_points(group=group)]
