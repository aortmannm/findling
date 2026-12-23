"""Who may call what: sign-in check, scopes, CSRF protection and security headers.

Default deny: every ``/api`` path needs a signed-in user or an API token, except
the few listed in ``_PUBLIC``. Each path needs a scope (``_SCOPES``, first match);
anything not listed needs ``admin``.

Cookie-authenticated requests that change something must carry the header
``X-Seekloft-CSRF: 1`` (a cross-site form can't set it) and, if the browser sends
an ``Origin``, it must be this site. Sign-in forms are checked the same way.
"""

import hashlib
import ipaddress
import re
from base64 import b64encode
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from seekloft.api.errors import Code, error_response
from seekloft.auth.service import Auth, Principal
from seekloft.auth.store import Scope
from seekloft.legacy import OLD_NAMES

COOKIE = "seekloft_session"
SECURE_COOKIE = "__Host-seekloft_session"  # browsers enforce Secure, Path=/ and no Domain
CSRF_HEADER = "X-Seekloft-CSRF"
# Accepted from before the renames (Findling, Recallo), so an update keeps people signed
# in and an app shell still cached on a phone keeps working. Only the new names are set.
LEGACY_COOKIES = tuple(f"{prefix}{old}_session" for old in OLD_NAMES for prefix in ("__Host-", ""))
LEGACY_CSRF_HEADERS = tuple(f"X-{old.capitalize()}-CSRF" for old in OLD_NAMES)


def session_cookie(request: Request) -> str | None:
    """The session id from the request's cookie, under its current or its old name."""
    for name in (SECURE_COOKIE, COOKIE, *LEGACY_COOKIES):
        if value := request.cookies.get(name):
            return value
    return None


_PUBLIC = {
    ("GET", "/api/v1/health"),
    ("GET", "/api/v1/auth/state"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/configure"),
    # The provider sends the browser back here cross-site, so the SameSite=Strict
    # session cookie is missing; the single-use, ten-minute `state` a user started
    # the flow with is what authorizes it (see api/oauth.py).
    ("GET", "/api/v1/oauth/callback"),
}
_PUBLIC_PREFIXES = ("/api/v1/hooks/",)  # webhooks carry their own per-source secret
_SCOPES: list[tuple[str, Scope | None]] = [
    ("/api/v1/auth/", None),  # any signed-in user: own account, sessions, tokens
    ("/api/v1/search", "search"),
    ("/api/v1/status", "search"),
    ("/api/v1/ask", "ask"),
    ("/api/v1/offline/", "offline"),
    ("/api/v1/items/", "offline"),
    ("/api/v1/users", "search"),  # user names, to share a source with
    # Own sources (each route checks who manages which source); the rest is admin.
    ("/api/v1/connectors/reload", "admin"),
    ("/api/v1/connectors", "sources"),
    ("/api/v1/sources", "sources"),
    ("/api/v1/oauth/", "sources"),
]
#: Paths an admin who still has to set up two-factor codes may use.
_ENROLL = ("/api/v1/auth/me", "/api/v1/auth/totp", "/api/v1/auth/logout")
_SAFE = {"GET", "HEAD", "OPTIONS"}

Handler = Callable[[Request], Awaitable[Response]]
Middleware = Callable[[Request, Handler], Awaitable[Response]]


#: Headers a reverse proxy adds to name the real client.
_FORWARDING = ("X-Forwarded-For", "X-Real-IP", "Forwarded")


@dataclass(frozen=True, slots=True)
class Client:
    address: str
    https: bool
    local: bool
    #: The request came through a proxy that isn't in ``trusted_proxies``: ``address``
    #: is the proxy's, and the real client is unknown.
    unverified_proxy: bool = False

    @property
    def known_address(self) -> str | None:
        """The client's address, or None if an untrusted proxy hides it."""
        return None if self.unverified_proxy else self.address


def client_of(request: Request, trusted: list[str]) -> Client:
    """The real client, reading X-Forwarded-* only from configured proxies."""
    networks = [ipaddress.ip_network(t, strict=False) for t in trusted]
    peer = request.client.host if request.client else ""
    address, https = peer, request.url.scheme == "https"
    unverified = False
    if not _in(peer, networks):
        # A proxy we weren't told to trust: whoever it forwards for could be anywhere,
        # so its (often private) address must not count as the client's.
        unverified = any(h in request.headers for h in _FORWARDING)
    else:
        hops = [
            h.strip() for h in request.headers.get("X-Forwarded-For", "").split(",") if h.strip()
        ]
        for hop in reversed(hops):  # the rightmost address no trusted proxy added
            address = hop
            if not _in(hop, networks):
                break
        proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip()
        https = proto == "https" if proto else https
    return Client(address, https, _loopback(address) and not unverified, unverified)


def _in(address: str, networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network]) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in n for n in networks)


def _loopback(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return address == "testclient"  # Starlette's test client


def _scope_for(path: str) -> Scope | None:
    """The scope a path needs; ``None``: any signed-in user."""
    for prefix, scope in _SCOPES:
        if path.startswith(prefix):
            return scope
    return "admin"


def csrf_ok(request: Request) -> bool:
    names = (CSRF_HEADER, *LEGACY_CSRF_HEADERS)
    marker = next((v for name in names if (v := request.headers.get(name))), None)
    if marker != "1":
        return False
    origin = request.headers.get("Origin")
    if origin is None:  # same-origin requests from older browsers; the header suffices
        return True
    host = request.headers.get("X-Forwarded-Host") or request.headers.get("Host", "")
    return re.sub(r"^https?://", "", origin) == host


def _deny(status: int, code: Code, message: str) -> JSONResponse:
    return error_response(status, code, message)


def guard(auth: Callable[[Request], Auth], trusted: Callable[[Request], list[str]]) -> Middleware:
    async def check(request: Request, call_next: Handler) -> Response:
        path, method = request.url.path, request.method
        client = client_of(request, trusted(request))
        request.state.client = client
        request.state.principal = None
        service = auth(request)
        mode = service.mode
        if (
            mode == "open"
            and path != "/api/v1/health"
            and not service.in_open_networks(client.known_address)
        ):
            return _deny(
                403,
                Code.OUTSIDE_OPEN_NETWORKS,
                "This Seekloft runs without login and answers only the networks in "
                "auth.open_networks. Behind a reverse proxy, list it in auth.trusted_proxies.",
            )
        if not path.startswith("/api/"):
            return await call_next(request)
        if (method, path) in _PUBLIC or path.startswith(_PUBLIC_PREFIXES):
            if method not in _SAFE and path.startswith("/api/v1/auth/") and not csrf_ok(request):
                return _deny(403, Code.CSRF_FAILED, "missing or foreign X-Seekloft-CSRF / Origin")
            return await call_next(request)

        if mode is None:
            return _deny(401, Code.NOT_SET_UP, "Seekloft is not set up yet: open it in a browser")
        if mode == "open":
            if path.startswith("/api/v1/auth/") and path != "/api/v1/auth/me":
                return _deny(404, Code.NO_ACCOUNTS, "there are no accounts in no-login mode")
            if method not in _SAFE and not csrf_ok(request):
                return _deny(403, Code.CSRF_FAILED, "missing or foreign X-Seekloft-CSRF / Origin")
            request.state.principal = service.open_principal()
            return await call_next(request)
        principal: Principal | None = None
        scheme, _, credential = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() == "bearer" and credential:
            principal = service.from_token(credential)
        else:
            session_id = session_cookie(request)
            if session_id:
                principal = service.from_session(session_id, local=client.local)
                if principal and method not in _SAFE and not csrf_ok(request):
                    return _deny(
                        403, Code.CSRF_FAILED, "missing or foreign X-Seekloft-CSRF / Origin"
                    )
        if principal is None:
            return _deny(401, Code.SIGN_IN_REQUIRED, "sign in required")
        if principal.must_enroll and not path.startswith(_ENROLL):
            return _deny(
                403,
                Code.TOTP_ENROLLMENT_REQUIRED,
                "set up two-factor codes first (required for admins)",
            )
        needed = _scope_for(path)
        if needed is not None and needed not in principal.scopes:
            return _deny(403, Code.MISSING_PERMISSION, f"needs the {needed!r} permission")
        account = path.startswith("/api/v1/auth/") and path != "/api/v1/auth/me"
        if account and principal.via == "token":
            return _deny(403, Code.TOKEN_NOT_ALLOWED, "API tokens can't manage accounts; sign in")
        request.state.principal = principal
        return await call_next(request)

    return check


def inline_script_hashes(web_dir: Path | None) -> list[str]:
    """CSP hashes of the inline scripts in the built pages (SvelteKit's bootstrap)."""
    if web_dir is None or not web_dir.is_dir():
        return []
    found: set[str] = set()
    for page in web_dir.rglob("*.html"):
        for script in re.findall(r"<script>(.*?)</script>", page.read_text(), re.DOTALL):
            found.add(
                "'sha256-" + b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'"
            )
    return sorted(found)


def security_headers(script_hashes: list[str]) -> Middleware:
    csp = "; ".join(
        [
            "default-src 'self'",
            "script-src 'self' 'wasm-unsafe-eval' " + " ".join(script_hashes),
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' data: blob:",
            "connect-src 'self'",
            "worker-src 'self' blob:",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
    )

    async def add(request: Request, call_next: Handler) -> Response:
        response = await call_next(request)
        headers = response.headers
        headers.setdefault("Content-Security-Policy", csp)
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Referrer-Policy", "no-referrer")
        headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.url.path.startswith("/api/"):
            headers.setdefault("Cache-Control", "no-store")
        client: Client | None = getattr(request.state, "client", None)
        if client and client.https:
            headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    return add
