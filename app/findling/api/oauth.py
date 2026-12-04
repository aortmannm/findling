"""Sign in a source with OAuth (admins): start, the provider's callback, or a pasted address.

Two ways back from the provider:

- **Redirect** (Findling has an https address, or runs on localhost): the provider
  sends the browser to ``/api/v1/oauth/callback``, which finishes the sign-in.
- **Paste** (plain http on a LAN address, which providers refuse as a redirect):
  the flow uses a loopback redirect (``http://127.0.0.1``). The browser ends on a
  page that doesn't load; the admin copies its address into the setup page, which
  posts it to ``/api/v1/oauth/finish``.

The refresh token never reaches the browser: the code is swapped on the server
and the token is stored encrypted with the source.
"""

import html
import logging
import re
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, ValidationError

from findling.api import sources
from findling.api.errors import ApiError, Code
from findling.oauth import FlowError
from findling.runtime import Runtime
from findling.sdk.oauth import SignInRequiredError

log = logging.getLogger("findling.api.oauth")

router = APIRouter()

CALLBACK = "/api/v1/oauth/callback"
LOOPBACK = "http://127.0.0.1"
_REDIRECT = re.compile(r"^https?://[^/?#\s]+" + re.escape(CALLBACK) + "$")


class StartIn(BaseModel):
    type: str = Field(min_length=1, max_length=64)
    source: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    settings: dict[str, Any]
    redirect_uri: str = Field(
        max_length=300,
        description=f"<Findling's address>{CALLBACK}, or {LOOPBACK} to paste the address "
        "the browser ends on.",
    )


class StartOut(BaseModel):
    authorize_url: str


class FinishIn(BaseModel):
    url: str = Field(min_length=1, max_length=4000, description="The address the browser ended on.")


class FinishOut(BaseModel):
    source: str


def _runtime(request: Request) -> Runtime:
    runtime: Runtime = request.app.state.runtime
    return runtime


@router.post("/api/v1/oauth/start")
def start(request: Request, body: StartIn) -> StartOut:
    """Begin signing in a source; send the browser to ``authorize_url``."""
    runtime = _runtime(request)
    principal = sources.principal_of(request)
    cls = sources.addable_type(runtime, principal, body.type)
    if cls.oauth is None:
        raise ApiError(404, Code.NOT_FOUND, f"{body.type!r} doesn't sign in with OAuth")
    if body.source in runtime.settings.connectors:
        raise ApiError(
            409, Code.DEFINED_IN_CONFIG, f"{body.source!r} is already defined in findling.toml"
        )
    if body.redirect_uri != LOOPBACK and not _REDIRECT.match(body.redirect_uri):
        raise ApiError(
            400, Code.INVALID_REQUEST, f"redirect_uri must be <address>{CALLBACK} or {LOOPBACK}"
        )
    sources.require_free_or_managed(runtime, principal, body.source)
    settings = sources.keep_secrets(
        runtime, body.type, body.source, sources.user_settings(cls, principal, body.settings)
    )
    try:
        cls.Config.model_validate(settings)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise ApiError(400, Code.INVALID_REQUEST, f"Invalid settings: {problems}") from None
    try:
        url = runtime.oauth.start(
            cls.oauth,
            type_name=body.type,
            source=body.source,
            settings=settings,
            redirect_uri=body.redirect_uri,
            owner_id=sources.owner_id(principal),
        )
    except FlowError as exc:
        raise ApiError(400, Code.INVALID_REQUEST, str(exc)) from None
    return StartOut(authorize_url=url)


@router.get(CALLBACK, include_in_schema=False)
def callback(request: Request) -> HTMLResponse:
    """Where the provider sends the browser back. Public: the ``state`` authorizes it."""
    query = request.query_params
    try:
        source = _complete(
            _runtime(request), query.get("state"), query.get("code"), query.get("error")
        )
    except ApiError as exc:
        return _back({"sign_in_error": exc.message})
    return _back({"signed_in": source})


@router.post("/api/v1/oauth/finish")
def finish(request: Request, body: FinishIn) -> FinishOut:
    """Finish a sign-in from the address the browser ended on (loopback redirect)."""
    query = parse_qs(urlsplit(body.url.strip()).query)

    def one(name: str) -> str | None:
        return query.get(name, [None])[0]

    return FinishOut(source=_complete(_runtime(request), one("state"), one("code"), one("error")))


def _complete(runtime: Runtime, state: str | None, code: str | None, error: str | None) -> str:
    if error:
        raise ApiError(400, Code.PROVIDER_ERROR, f"The provider reported: {error}")
    if not state or not code:
        raise ApiError(
            400, Code.INVALID_REQUEST, "That address has no code and state; copy the whole address"
        )
    try:
        signed_in = runtime.oauth.finish(state, code)
    except (FlowError, SignInRequiredError) as exc:
        raise ApiError(400, Code.INVALID_REQUEST, str(exc)) from None
    except httpx.HTTPError as exc:
        log.warning("token exchange failed", extra={"error": str(exc)})
        raise ApiError(
            502, Code.UPSTREAM_ERROR, f"The provider's token endpoint failed: {exc}"
        ) from None
    sources.store(
        runtime,
        signed_in.type_name,
        signed_in.source,
        signed_in.settings,
        owner_id=signed_in.owner_id,
    )
    return signed_in.source


def _back(params: dict[str, str]) -> HTMLResponse:
    """A same-site hop to the setup page: after a cross-site redirect the browser
    leaves out the SameSite=Strict session cookie; a navigation from our own page
    sends it again."""
    target = html.escape(f"/setup?{urlencode(params)}", quote=True)
    page = (
        "<!doctype html><meta charset=utf-8>"
        f'<meta http-equiv="refresh" content="0;url={target}">'
        f'<title>Findling</title><p><a href="{target}">Back to Findling</a></p>'
    )
    return HTMLResponse(
        page, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    )
