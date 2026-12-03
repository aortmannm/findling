"""Sign-in, sessions, two-factor codes, API tokens and (for admins) users."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Request, Response
from pydantic import BaseModel, Field

from findling.api.auth import COOKIE, LEGACY_COOKIES, SECURE_COOKIE, Client, session_cookie
from findling.api.errors import ApiError, Code
from findling.auth import passwords, totp
from findling.auth.service import DAY, Auth, Outcome, Principal
from findling.auth.store import ApiToken, Scope, User

router = APIRouter(prefix="/api/v1")


class StateOut(BaseModel):
    mode: Literal["accounts", "open"] | None = Field(
        description="None until the first-start wizard has run."
    )
    mode_fixed: bool = Field(description="Set in the configuration; the wizard can't change it.")
    needs_https: bool
    private_network: bool = Field(description="Whether this client may use no-login mode.")
    setup_code_required: bool = Field(description="The wizard needs the code from the log.")


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)
    code: str = Field("", max_length=32, description="Two-factor or recovery code.")


class ConfigureIn(BaseModel):
    mode: Literal["accounts", "open"]
    code: str = Field("", max_length=64, description="One-time setup code from the server.")
    username: str = Field("", max_length=64, description="New admin (accounts, none yet).")
    password: str = Field("", max_length=1024)
    current_password: str = Field("", max_length=1024, description="Instead of a code: admin.")
    totp_code: str = Field("", max_length=32)


class MeOut(BaseModel):
    username: str
    role: Literal["admin", "user"]
    totp_enabled: bool
    must_enroll: bool
    via: Literal["session", "token", "open"]


class SessionOut(BaseModel):
    id: str
    current: bool
    created: datetime
    last_seen: datetime
    agent: str
    address: str


class PasswordIn(BaseModel):
    current: str = Field(max_length=1024)
    new: str = Field(max_length=1024)


class TotpStartOut(BaseModel):
    secret: str
    uri: str


class CodeIn(BaseModel):
    code: str = Field(max_length=32)


class RecoveryOut(BaseModel):
    recovery_codes: list[str]


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[Scope] = Field(min_length=1)


class TokenOut(BaseModel):
    id: int
    name: str
    hint: str
    scopes: list[Scope]
    created: datetime
    last_used: datetime | None


class NewTokenOut(TokenOut):
    token: str = Field(description="Shown once; store it now.")


class UserIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)
    role: Literal["admin", "user"] = "user"


class UserOut(BaseModel):
    id: int
    username: str
    role: Literal["admin", "user"]
    totp_enabled: bool


def _auth(request: Request) -> Auth:
    auth: Auth = request.app.state.runtime.auth
    return auth


def _client(request: Request) -> Client:
    client: Client = request.state.client
    return client


def _me(request: Request) -> Principal:
    principal: Principal | None = request.state.principal
    if principal is None:
        raise ApiError(401, Code.SIGN_IN_REQUIRED, "sign in required")
    return principal


def _when(timestamp: float) -> datetime:
    return datetime.fromtimestamp(timestamp, UTC)


def _require_secure_transport(request: Request) -> None:
    client = _client(request)
    if not (client.https or client.local or _auth(request).settings.allow_insecure_http):
        raise ApiError(
            403,
            Code.HTTPS_REQUIRED,
            "Passwords are only sent over HTTPS. Put Findling behind an HTTPS proxy, or, on a "
            "network you trust, set FINDLING_AUTH__ALLOW_INSECURE_HTTP=true.",
        )


def _start_session(request: Request, response: Response, user: User) -> None:
    client = _client(request)
    auth = _auth(request)
    session_id = auth.store.create_session(
        user.id, agent=request.headers.get("User-Agent", ""), address=client.address
    )
    response.set_cookie(
        SECURE_COOKIE if client.https else COOKIE,
        session_id,
        max_age=int(auth.settings.session_max_days * DAY),
        httponly=True,
        secure=client.https,
        samesite="strict",
        path="/",
    )


def _end_session(response: Response) -> None:
    for name in (COOKIE, SECURE_COOKIE, *LEGACY_COOKIES):
        response.delete_cookie(name, path="/", secure=name.startswith("__Host-"), httponly=True)
    # Wipes this site's IndexedDB, caches and service worker: the phone copy goes too.
    response.headers["Clear-Site-Data"] = '"cache", "storage"'


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id, username=user.username, role=user.role, totp_enabled=user.totp_enabled
    )


def _token_out(t: ApiToken) -> TokenOut:
    return TokenOut(
        id=t.id,
        name=t.name,
        hint=t.hint,
        scopes=sorted(t.scopes),
        created=_when(t.created),
        last_used=_when(t.last_used) if t.last_used else None,
    )


# -- signing in ------------------------------------------------------------------------------


@router.get("/auth/state")
def state(request: Request) -> StateOut:
    """Public: the access mode, and whether this client needs HTTPS or may go without login."""
    client = _client(request)
    auth = _auth(request)
    insecure = not (client.https or client.local or auth.settings.allow_insecure_http)
    return StateOut(
        mode=auth.mode,
        mode_fixed=auth.settings.mode is not None,
        needs_https=insecure,
        private_network=auth.in_open_networks(client.known_address),
        setup_code_required=auth.mode is None
        and not auth.may_configure_freely(client.known_address),
    )


@router.post("/auth/configure")
def configure(request: Request, response: Response, body: ConfigureIn) -> StateOut:
    """Choose the access mode: the first-start wizard, or a later change.

    Needs the one-time setup code from the server log (``findling auth setup-code``
    makes a new one), or, in accounts mode, a signed-in admin's password (and
    two-factor code). Without login, changes always need the setup code. The first
    run needs no code from loopback or a private network (unless
    ``auth.require_setup_code``); a client behind an untrusted proxy counts as public.
    """
    auth = _auth(request)
    client = _client(request)
    if auth.may_configure_freely(client.known_address):
        allowed = True  # first run, from this machine or a private network
    elif body.code:
        allowed = auth.check_setup_code(body.code)
    else:
        allowed = _admin_confirms(request, body)
    if not allowed:
        raise ApiError(
            403,
            Code.SETUP_CODE_REQUIRED,
            "Sign in as admin, or use a setup code: `findling auth setup-code` on the server.",
        )
    if body.mode == "open" and not auth.in_open_networks(client.known_address):
        raise ApiError(
            400,
            Code.OUTSIDE_OPEN_NETWORKS,
            "No-login mode answers only the networks in auth.open_networks, and you are not "
            "on one.",
        )
    if body.mode == "accounts":
        _require_secure_transport(request)
    result = auth.configure(body.mode, username=body.username, password=body.password)
    if isinstance(result, str):
        raise ApiError(400, Code.INVALID_REQUEST, result)
    if isinstance(result, User):
        _start_session(request, response, result)
    return state(request)


def _admin_confirms(request: Request, body: ConfigureIn) -> bool:
    """A signed-in admin re-enters their password (and code) to change the mode."""
    auth = _auth(request)
    if auth.mode != "accounts":
        return False
    session_id = session_cookie(request)
    principal = auth.from_session(session_id, local=_client(request).local) if session_id else None
    if principal is None or principal.user.role != "admin":
        return False
    result = auth.login(
        principal.user.username,
        body.current_password,
        body.totp_code,
        address=_client(request).address,
    )
    return result.outcome is Outcome.OK


@router.post("/auth/login")
def login(request: Request, response: Response, body: LoginIn) -> MeOut:
    _require_secure_transport(request)
    auth = _auth(request)
    result = auth.login(body.username, body.password, body.code, address=_client(request).address)
    if result.outcome is Outcome.THROTTLED:
        raise ApiError(
            429,
            Code.THROTTLED,
            "Too many failed attempts. Try again later.",
            headers={"Retry-After": str(int(result.retry_after) + 1)},
        )
    if result.outcome is Outcome.TOTP_REQUIRED:
        raise ApiError(401, Code.TOTP_REQUIRED, "Enter the two-factor code.")
    if result.outcome is Outcome.FAILED or result.user is None:
        raise ApiError(401, Code.WRONG_CREDENTIALS, "Wrong user name, password or code.")
    _start_session(request, response, result.user)
    user = result.user
    return MeOut(
        username=user.username,
        role=user.role,
        totp_enabled=user.totp_enabled,
        must_enroll=False,
        via="session",
    )


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> dict[str, bool]:
    me = _me(request)
    if me.session_hash:
        _auth(request).store.delete_session(me.session_hash)
    _end_session(response)
    return {"ok": True}


@router.post("/auth/logout-everywhere")
def logout_everywhere(request: Request, response: Response) -> dict[str, bool]:
    me = _me(request)
    _auth(request).store.delete_sessions(me.user.id)
    _end_session(response)
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request) -> MeOut:
    p = _me(request)
    return MeOut(
        username=p.user.username,
        role=p.user.role,
        totp_enabled=p.user.totp_enabled,
        must_enroll=p.must_enroll,
        via=p.via,
    )


# -- sessions and password -------------------------------------------------------------------


@router.get("/auth/sessions")
def sessions(request: Request) -> list[SessionOut]:
    p = _me(request)
    return [
        SessionOut(
            id=s.id_hash,
            current=s.id_hash == p.session_hash,
            created=_when(s.created),
            last_seen=_when(s.last_seen),
            agent=s.agent,
            address=s.address,
        )
        for s in _auth(request).store.sessions(p.user.id)
    ]


@router.delete("/auth/sessions/{session_id}")
def revoke_session(request: Request, session_id: str) -> dict[str, bool]:
    p = _me(request)
    if not _auth(request).store.delete_session(session_id, user_id=p.user.id):
        raise ApiError(404, Code.NOT_FOUND, "no such session")
    return {"ok": True}


@router.post("/auth/password")
def change_password(request: Request, body: PasswordIn) -> dict[str, bool]:
    p = _me(request)
    auth = _auth(request)
    if not passwords.verify_password(p.user.password_hash, body.current):
        raise ApiError(400, Code.WRONG_PASSWORD, "The current password is wrong.")
    problem = passwords.password_problem(
        body.new, p.user.username, auth.settings.password_min_length
    )
    if problem:
        raise ApiError(400, Code.INVALID_REQUEST, problem)
    auth.store.set_password(p.user.id, passwords.hash_password(body.new))
    auth.store.delete_sessions(p.user.id, keep=p.session_hash)  # sign out other devices
    return {"ok": True}


# -- two-factor codes ------------------------------------------------------------------------


@router.post("/auth/totp/start")
def totp_start(request: Request) -> TotpStartOut:
    p = _me(request)
    if p.user.totp_enabled:
        raise ApiError(
            400, Code.TOTP_ALREADY_ENABLED, "Two-factor codes are already on; turn them off first."
        )
    secret = _auth(request).start_totp(p.user)
    return TotpStartOut(secret=secret, uri=totp.uri(secret, p.user.username))


@router.post("/auth/totp/enable")
def totp_enable(request: Request, body: CodeIn) -> RecoveryOut:
    codes = _auth(request).enable_totp(_me(request).user, body.code)
    if codes is None:
        raise ApiError(
            400, Code.WRONG_CODE, "That code doesn't match. Check the phone's clock and try again."
        )
    return RecoveryOut(recovery_codes=codes)


@router.post("/auth/totp/disable")
def totp_disable(
    request: Request, password: Annotated[str, Body(embed=True, max_length=1024)]
) -> dict[str, bool]:
    p = _me(request)
    if not passwords.verify_password(p.user.password_hash, password):
        raise ApiError(400, Code.WRONG_PASSWORD, "The password is wrong.")
    _auth(request).disable_totp(p.user)
    return {"ok": True}


# -- API tokens ------------------------------------------------------------------------------


@router.get("/auth/tokens")
def tokens(request: Request) -> list[TokenOut]:
    return [_token_out(t) for t in _auth(request).store.tokens(_me(request).user.id)]


@router.post("/auth/tokens")
def create_token(request: Request, body: TokenIn) -> NewTokenOut:
    p = _me(request)
    if not set(body.scopes) <= p.user.scopes:
        raise ApiError(
            403,
            Code.MISSING_PERMISSION,
            f"you can grant only: {', '.join(sorted(p.user.scopes))}",
        )
    token, value = _auth(request).store.create_token(p.user.id, body.name, body.scopes)
    return NewTokenOut(**_token_out(token).model_dump(), token=value)


@router.delete("/auth/tokens/{token_id}")
def delete_token(request: Request, token_id: int) -> dict[str, bool]:
    if not _auth(request).store.delete_token(token_id, _me(request).user.id):
        raise ApiError(404, Code.NOT_FOUND, "no such token")
    return {"ok": True}


# -- users (admins) --------------------------------------------------------------------------


@router.get("/admin/users")
def users(request: Request) -> list[UserOut]:
    return [_user_out(u) for u in _auth(request).store.users()]


@router.post("/admin/users")
def add_user(request: Request, body: UserIn) -> UserOut:
    result = _auth(request).create_user(body.username, body.password, body.role)
    if isinstance(result, str):
        raise ApiError(400, Code.INVALID_REQUEST, result)
    return _user_out(result)


@router.delete("/admin/users/{user_id}")
def delete_user(request: Request, user_id: int) -> dict[str, bool]:
    if user_id == _me(request).user.id:
        raise ApiError(400, Code.INVALID_REQUEST, "You can't delete your own account.")
    _auth(request).store.delete_user(user_id)
    return {"ok": True}
