"""The ``[auth]`` settings."""

from pydantic import BaseModel, ConfigDict, Field


class AuthSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_idle_days: int = Field(30, ge=1, description="A session ends after this long unused.")
    session_max_days: int = Field(365, ge=1, description="A session ends after this long anyway.")
    require_2fa_for_admins: bool = Field(
        False,
        description="Admins must set up two-factor codes before they can use Recallo "
        "from anywhere but localhost.",
    )
    password_min_length: int = Field(12, ge=8)
    trusted_proxies: list[str] = Field(
        default_factory=list,
        description="Addresses or networks (CIDR) of reverse proxies whose X-Forwarded-For "
        "and X-Forwarded-Proto headers are trusted.",
    )
    allow_insecure_http: bool = Field(
        False,
        description="Allow signing in over plain HTTP from other hosts. Only for networks "
        "that encrypt on their own, such as a WireGuard/Tailscale VPN.",
    )
