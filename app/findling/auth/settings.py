"""The ``[auth]`` settings."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AccessMode = Literal["accounts", "open"]

#: Private address ranges, for owners who want no-login mode limited to them:
#: loopback, RFC 1918, CGNAT (Tailscale), IPv6 ULA and link-local.
PRIVATE_NETWORKS = [
    "127.0.0.0/8",
    "::1/128",
    "10.0.0.0/8",  # privacy:allow - a standard private range, not an address
    "172.16.0.0/12",  # privacy:allow - a standard private range, not an address
    "192.168.0.0/16",  # privacy:allow - a standard private range, not an address
    "100.64.0.0/10",
    "169.254.0.0/16",
    "fc00::/7",
    "fe80::/10",
]


class AuthSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: AccessMode | None = Field(
        None,
        description="Fix the access mode here ('accounts' or 'open') instead of choosing it "
        "in the first-start wizard; the web app can't change it then.",
    )
    require_setup_code: bool = Field(
        False,
        description="Make the first-start wizard ask for a one-time code from the server "
        "log. Off: the first visitor sets Findling up (like Immich), so finish setup right "
        "after starting it.",
    )
    open_networks: list[str] = Field(
        default_factory=list,
        description="Optional: without login ('open' mode), answer only clients in these "
        "networks (CIDR), e.g. the ranges in PRIVATE_NETWORKS. Empty: everyone who can "
        "reach Findling; that is the owner's choice.",
    )
    session_idle_days: int = Field(30, ge=1, description="A session ends after this long unused.")
    session_max_days: int = Field(365, ge=1, description="A session ends after this long anyway.")
    require_2fa_for_admins: bool = Field(
        False,
        description="Admins must set up two-factor codes before they can use Findling "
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
