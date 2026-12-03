"""The ``[auth]`` settings."""

import ipaddress
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AccessMode = Literal["accounts", "open"]

#: Private address ranges: loopback, RFC 1918, CGNAT (Tailscale), IPv6 ULA and
#: link-local. The first-start wizard needs no setup code from them, and no-login
#: mode answers only them unless ``open_networks`` says otherwise.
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
#: ``open_networks`` value for no-login mode without any network limit.
EVERYONE = ["0.0.0.0/0", "::/0"]


class AuthSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: AccessMode | None = Field(
        None,
        description="Fix the access mode here ('accounts' or 'open') instead of choosing it "
        "in the first-start wizard; the web app can't change it then.",
    )
    require_setup_code: bool = Field(
        False,
        description="Make the first-start wizard ask for the one-time code from the server "
        "log from every client. Off: only clients outside loopback and the private networks "
        "(PRIVATE_NETWORKS) need it.",
    )
    open_networks: list[str] = Field(
        default_factory=lambda: list(PRIVATE_NETWORKS),
        min_length=1,
        description="Without login ('open' mode), answer only clients in these networks "
        '(CIDR). Default: the private networks. ["0.0.0.0/0", "::/0"] answers everyone '
        "who can reach Findling.",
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

    @field_validator("open_networks", "trusted_proxies")
    @classmethod
    def _networks(cls, value: list[str]) -> list[str]:
        for network in value:
            try:
                ipaddress.ip_network(network, strict=False)
            except ValueError:
                raise ValueError(
                    f"{network!r} is not an address or network; use CIDR like 192.0.2.0/24"
                ) from None
        return value
