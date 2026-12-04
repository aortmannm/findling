"""Sign-in flows in progress on the setup page (OAuth 2 authorization code + PKCE).

An admin starts a flow; Findling keeps its PKCE verifier and the entered settings
here, keyed by a random ``state``, for ten minutes. The provider sends the browser
back with ``code`` and ``state``; :meth:`OAuthFlows.finish` checks the state, takes
the flow out (single use) and swaps the code for a refresh token on the server.
"""

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx

from findling.sdk.oauth import OAuthSpec, authorize_url, exchange_code, pkce_pair

FLOW_SECONDS = 600.0


class FlowError(ValueError):
    """The sign-in can't complete; the message says why."""


@dataclass(frozen=True, slots=True)
class Flow:
    type_name: str
    source: str
    settings: dict[str, Any]
    spec: OAuthSpec
    redirect_uri: str
    verifier: str
    started: float
    owner_id: int | None = None


@dataclass(frozen=True, slots=True)
class SignedIn:
    type_name: str
    source: str
    settings: dict[str, Any]  # with the refresh token in spec.token_field
    #: The account that started the sign-in; it owns the source.
    owner_id: int | None = None


class OAuthFlows:
    def __init__(self, *, transport: httpx.BaseTransport | None = None) -> None:
        self._flows: dict[str, Flow] = {}
        self._lock = threading.Lock()
        self.transport = transport

    def start(
        self,
        spec: OAuthSpec,
        *,
        type_name: str,
        source: str,
        settings: dict[str, Any],
        redirect_uri: str,
        owner_id: int | None = None,
    ) -> str:
        """The provider's sign-in address for a new flow."""
        client_id = str(settings.get(spec.client_id_field) or "")
        if not client_id or not settings.get(spec.client_secret_field):
            raise FlowError("enter the OAuth client ID and secret first")
        state = secrets.token_urlsafe(32)
        verifier, challenge = pkce_pair()
        with self._lock:
            self._forget_old()
            self._flows[state] = Flow(
                type_name,
                source,
                dict(settings),
                spec,
                redirect_uri,
                verifier,
                time.monotonic(),
                owner_id,
            )
        return authorize_url(
            spec, client_id=client_id, redirect_uri=redirect_uri, state=state, challenge=challenge
        )

    def finish(self, state: str, code: str) -> SignedIn:
        with self._lock:
            self._forget_old()
            flow = self._flows.pop(state, None)
        if flow is None:
            raise FlowError("this sign-in is unknown or older than ten minutes; start it again")
        spec, settings = flow.spec, flow.settings
        token_url = str(settings.get(spec.token_url_field or "", "") or spec.token_url)
        token = exchange_code(
            token_url,
            code=code,
            verifier=flow.verifier,
            client_id=str(settings[spec.client_id_field]),
            client_secret=str(settings[spec.client_secret_field]),
            redirect_uri=flow.redirect_uri,
            transport=self.transport,
        )
        return SignedIn(
            flow.type_name, flow.source, {**settings, spec.token_field: token}, flow.owner_id
        )

    def _forget_old(self) -> None:
        now = time.monotonic()
        for state, flow in list(self._flows.items()):
            if now - flow.started > FLOW_SECONDS:
                del self._flows[state]
