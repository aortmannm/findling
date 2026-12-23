"""Exceptions shared across Seekloft."""

from pydantic import ValidationError


class SeekloftError(Exception):
    """Base class for Seekloft's own errors. The message says how to fix the problem."""


class ConfigError(SeekloftError):
    """The configuration is invalid."""

    @classmethod
    def from_validation(cls, exc: ValidationError, *, section: str) -> "ConfigError":
        """One readable line per problem, each naming the setting as written in seekloft.toml.

        ``section`` is the TOML section the validated data came from, e.g.
        ``connectors.paperless``; ``"seekloft"`` means the top level.
        """
        lines = []
        for error in exc.errors():
            path = ".".join(str(part) for part in error["loc"])
            where = path if section == "seekloft" else ".".join(p for p in (section, path) if p)
            lines.append(f"  {where or section}: {error['msg']}")
        return cls("Invalid configuration:\n" + "\n".join(lines))
