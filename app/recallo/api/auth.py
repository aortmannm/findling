"""One shared access token for the whole API.

With ``access_token`` set, every ``/api/v1`` call needs ``Authorization: Bearer
<token>``. Exceptions: ``/api/v1/health`` (for container health checks),
``/api/v1/hooks/*`` (webhooks carry their own per-source secret) and the offline
model's files (public model weights). The web app's
static files hold no data and stay public; the app asks for the token once and
remembers it.
"""

import hmac
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from pydantic import SecretStr

# The offline model is public weights; the browser fetches it without our header.
_OPEN = ("/api/v1/health", "/api/v1/hooks/", "/api/v1/openapi.json", "/api/v1/offline/model/")

Handler = Callable[[Request], Awaitable[Response]]


def token_guard(
    token: Callable[[Request], SecretStr | None],
) -> Callable[[Request, Handler], Awaitable[Response]]:
    """HTTP middleware; ``token`` reads the configured token (``None``: no protection)."""

    async def guard(request: Request, call_next: Handler) -> Response:
        path = request.url.path
        expected = token(request)
        if expected is None or not path.startswith("/api/") or path.startswith(_OPEN):
            return await call_next(request)
        scheme, _, given = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() == "bearer" and hmac.compare_digest(
            given.encode(), expected.get_secret_value().encode()
        ):
            return await call_next(request)
        return JSONResponse(
            {"detail": "access token required"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )

    return guard
