"""Health reports shared by connectors, the index and embedders."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Health:
    """Result of a health check. ``detail`` says what is wrong, in words a user can act on."""

    ok: bool
    detail: str = ""

    @classmethod
    def healthy(cls, detail: str = "") -> "Health":
        return cls(ok=True, detail=detail)

    @classmethod
    def failing(cls, detail: str) -> "Health":
        return cls(ok=False, detail=detail)
