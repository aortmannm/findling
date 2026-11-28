"""Exceptions shared across Recallo."""

from pydantic import ValidationError


class RecalloError(Exception):
    """Base class for Recallo's own errors. The message says how to fix the problem."""


class ConfigError(RecalloError):
    """The configuration is invalid."""

    @classmethod
    def from_validation(cls, exc: ValidationError, *, section: str) -> "ConfigError":
        """One readable line per problem, each naming the setting as written in recallo.toml.

        ``section`` is the TOML section the validated data came from, e.g.
        ``connectors.paperless``; ``"recallo"`` means the top level.
        """
        lines = []
        for error in exc.errors():
            path = ".".join(str(part) for part in error["loc"])
            where = path if section == "recallo" else ".".join(p for p in (section, path) if p)
            lines.append(f"  {where or section}: {error['msg']}")
        return cls("Invalid configuration:\n" + "\n".join(lines))
