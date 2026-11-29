"""Sign-in, sessions, two-factor codes, API tokens and (for admins) users."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, HTTPException, Request, Response
from pydantic import BaseModel, Field

from recallo.api.auth import COOKIE, SECURE_COOKIE, Client
from recallo.auth import passwords, totp
from recallo.auth.service import DAY, Auth, Outcome, Principal
from recallo.auth.store import ApiToken, Scope, User

router = APIRouter(prefix="/api/v1")


class StateOut(BaseModel):
    first_run: bool
    needs_https: bool


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)
    code: str = Field("", max_length=32, description="Two-factor or recovery code.")


class FirstRunIn(BaseModel):
    code: str = Field(max_length=64)
    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)


class MeOut(BaseModel):
    username: str
    role: Literal["admin", "user"]
    totp_enabled: bool
    must_enroll: bool
    via: Literal["session", "token"]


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
        raise HTTPException(401, "sign in required")
    return principal


def _when(timestamp: float) -> datetime:
    return datetime.fromtimestamp(timestamp, UTC)


def _require_secure_transport(request: Request) -> None:
    client = _client(request)
    if not (client.https or client.local or _auth(request).settings.allow_insecure_http):
        raise HTTPException(
            403, "Sign in only over HTTPS. Put Recallo behind a TLS proxy or use a VPN."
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
    for name in (COOKIE, SECURE_COOKIE):
        response.delete_cookie(name, path="/", secure=name == SECURE_COOKIE, httponly=True)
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
    """Public: whether the first admin still has to be created, and whether HTTPS is missing."""
    client = _client(request)
    insecure = not (client.https or client.local or _auth(request).settings.allow_insecure_http)
    return StateOut(first_run=not _auth(request).store.has_users(), needs_https=insecure)


@router.post("/auth/first-run")
def first_run(request: Request, response: Response, body: FirstRunIn) -> MeOut:
    """Create the first admin with the one-time code from the server log."""
    _require_secure_transport(request)
    auth = _auth(request)
    result = auth.first_run(body.code, body.username, body.password)
    if isinstance(result, str):
        raise HTTPException(400, result)
    _start_session(request, response, result)
    return MeOut(
        username=result.username,
        role=result.role,
        totp_enabled=False,
        must_enroll=False,
        via="session",
    )


@router.post("/auth/login")
def login(request: Request, response: Response, body: LoginIn) -> MeOut:
    _require_secure_transport(request)
    auth = _auth(request)
    result = auth.login(body.username, body.password, body.code, address=_client(request).address)
    if result.outcome is Outcome.THROTTLED:
        raise HTTPException(
            429,
            "Too many failed attempts. Try again later.",
            headers={"Retry-After": str(int(result.retry_after) + 1)},
        )
    if result.outcome is Outcome.TOTP_REQUIRED:
        raise HTTPException(401, "totp_required")
    if result.outcome is Outcome.FAILED or result.user is None:
        raise HTTPException(401, "Wrong user name, password or code.")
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
        raise HTTPException(404, "no such session")
    return {"ok": True}


@router.post("/auth/password")
def change_password(request: Request, body: PasswordIn) -> dict[str, bool]:
    p = _me(request)
    auth = _auth(request)
    if not passwords.verify_password(p.user.password_hash, body.current):
        raise HTTPException(400, "The current password is wrong.")
    problem = passwords.password_problem(
        body.new, p.user.username, auth.settings.password_min_length
    )
    if problem:
        raise HTTPException(400, problem)
    auth.store.set_password(p.user.id, passwords.hash_password(body.new))
    auth.store.delete_sessions(p.user.id, keep=p.session_hash)  # sign out other devices
    return {"ok": True}


# -- two-factor codes ------------------------------------------------------------------------


@router.post("/auth/totp/start")
def totp_start(request: Request) -> TotpStartOut:
    p = _me(request)
    if p.user.totp_enabled:
        raise HTTPException(400, "Two-factor codes are already on; turn them off first.")
    secret = _auth(request).start_totp(p.user)
    return TotpStartOut(secret=secret, uri=totp.uri(secret, p.user.username))


@router.post("/auth/totp/enable")
def totp_enable(request: Request, body: CodeIn) -> RecoveryOut:
    codes = _auth(request).enable_totp(_me(request).user, body.code)
    if codes is None:
        raise HTTPException(400, "That code doesn't match. Check the phone's clock and try again.")
    return RecoveryOut(recovery_codes=codes)


@router.post("/auth/totp/disable")
def totp_disable(
    request: Request, password: Annotated[str, Body(embed=True, max_length=1024)]
) -> dict[str, bool]:
    p = _me(request)
    if not passwords.verify_password(p.user.password_hash, password):
        raise HTTPException(400, "The password is wrong.")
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
        raise HTTPException(403, f"you can grant only: {', '.join(sorted(p.user.scopes))}")
    token, value = _auth(request).store.create_token(p.user.id, body.name, body.scopes)
    return NewTokenOut(**_token_out(token).model_dump(), token=value)


@router.delete("/auth/tokens/{token_id}")
def delete_token(request: Request, token_id: int) -> dict[str, bool]:
    if not _auth(request).store.delete_token(token_id, _me(request).user.id):
        raise HTTPException(404, "no such token")
    return {"ok": True}


# -- users (admins) --------------------------------------------------------------------------


@router.get("/admin/users")
def users(request: Request) -> list[UserOut]:
    return [_user_out(u) for u in _auth(request).store.users()]


@router.post("/admin/users")
def add_user(request: Request, body: UserIn) -> UserOut:
    result = _auth(request).create_user(body.username, body.password, body.role)
    if isinstance(result, str):
        raise HTTPException(400, result)
    return _user_out(result)


@router.delete("/admin/users/{user_id}")
def delete_user(request: Request, user_id: int) -> dict[str, bool]:
    if user_id == _me(request).user.id:
        raise HTTPException(400, "You can't delete your own account.")
    _auth(request).store.delete_user(user_id)
    return {"ok": True}
