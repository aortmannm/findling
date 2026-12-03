"""OAuth 2 for connectors: the authorization code flow with PKCE, and refresh tokens.

A connector that signs in with OAuth sets ``oauth = OAuthSpec(...)``. The setup page
then shows a sign-in button instead of a token field: Findling sends the admin to the
provider, receives the code on its own callback, swaps it for a refresh token on the
server and stores that in the source's settings (encrypted). The browser never sees
a token. At sync time :class:`RefreshTokenAuth` turns the refresh token into short
access tokens.

The token endpoint is the only ``POST`` this involves. It issues tokens and changes
nothing in the user's data, so it goes through its own small client, not the
connector's read-only one.
"""

import base64
import hashlib
import secrets
import threading
import time
from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import httpx


class SignInRequiredError(RuntimeError):
    """The refresh token is missing, revoked or expired: sign in again on the setup page."""


@dataclass(frozen=True, slots=True)
class OAuthSpec:
    """Where and how a connector signs in.

    ``*_field`` name the connector's config fields that hold the client id, the
    client secret and (written by Findling) the refresh token.
    """

    provider: str  # shown on the button: "Sign in with <provider>"
    authorize_url: str
    token_url: str
    scopes: tuple[str, ...]
    client_id_field: str = "client_id"
    client_secret_field: str = "client_secret"  # noqa: S105 - field names, not secrets
    token_field: str = "refresh_token"  # noqa: S105
    #: Extra query parameters for the authorize URL (e.g. Google's access_type=offline).
    extra_params: Mapping[str, str] = field(default_factory=dict)
    #: The config field holding the token endpoint, if a test or proxy may change it.
    token_url_field: str | None = None


def pkce_pair() -> tuple[str, str]:
    """``(verifier, S256 challenge)`` as in RFC 7636."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def authorize_url(
    spec: OAuthSpec, *, client_id: str, redirect_uri: str, state: str, challenge: str
) -> str:
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": " ".join(spec.scopes),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        **spec.extra_params,
    }
    return f"{spec.authorize_url}?{urlencode(params)}"


def _token_request(
    token_url: str,
    data: dict[str, str],
    *,
    transport: httpx.BaseTransport | None,
    timeout: float,
) -> dict[str, Any]:
    with httpx.Client(transport=transport, timeout=timeout) as client:
        response = client.post(token_url, data=data, headers={"Accept": "application/json"})
    try:
        body: dict[str, Any] = response.json()
    except ValueError:
        body = {}
    if response.status_code in (400, 401) and body.get("error") in (
        "invalid_grant",
        "invalid_client",
        "unauthorized_client",
    ):
        detail = body.get("error_description") or body["error"]
        raise SignInRequiredError(f"the provider refused the sign-in: {detail}")
    response.raise_for_status()
    return body


def exchange_code(
    token_url: str,
    *,
    code: str,
    verifier: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 30.0,
) -> str:
    """The refresh token for an authorization code."""
    body = _token_request(
        token_url,
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
        },
        transport=transport,
        timeout=timeout,
    )
    token = body.get("refresh_token")
    if not isinstance(token, str) or not token:
        raise SignInRequiredError(
            "the provider sent no refresh token; remove Findling's access in your account "
            "settings and sign in again"
        )
    return token


class RefreshTokenAuth(httpx.Auth):
    """``Authorization: Bearer <access token>``, refreshed from a refresh token.

    Access tokens are cached until shortly before they expire; a 401 refreshes once.
    Thread-safe.
    """

    def __init__(
        self,
        token_url: str,
        *,
        client_id: str,
        client_secret: str,
        refresh_token: str | None,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._token_url = token_url
        self._form = {
            "grant_type": "refresh_token",
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token or "",
        }
        self._transport = transport
        self._timeout = timeout
        self._lock = threading.Lock()
        self._access: str | None = None
        self._expires = 0.0

    def access_token(self, *, renew: bool = False) -> str:
        with self._lock:
            if renew or self._access is None or time.monotonic() >= self._expires:
                if not self._form["refresh_token"]:
                    raise SignInRequiredError("not signed in yet")
                body = _token_request(
                    self._token_url, self._form, transport=self._transport, timeout=self._timeout
                )
                access = body.get("access_token")
                if not isinstance(access, str):
                    raise SignInRequiredError("the provider sent no access token")
                self._access = access
                lifetime = float(body.get("expires_in", 3600))
                self._expires = time.monotonic() + max(30.0, lifetime - 60.0)
            return self._access

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["Authorization"] = f"Bearer {self.access_token()}"
        response = yield request
        if response.status_code == 401:
            request.headers["Authorization"] = f"Bearer {self.access_token(renew=True)}"
            yield request
