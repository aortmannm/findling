"""Sign-in logic: passwords, two-factor codes, throttling, first run, principals."""

import logging
import secrets
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from recallo.auth import passwords, totp
from recallo.auth.settings import AuthSettings
from recallo.auth.store import AuthStore, Role, Scope, User, digest

log = logging.getLogger("recallo.auth")

DAY = 86400.0
# Failed sign-ins: the first few are free, then each doubles the wait (1 s ... 15 min).
_FREE_PER_ACCOUNT = 5
_FREE_PER_ADDRESS = 20
_BASE_WAIT = 1.0
_MAX_WAIT = 900.0
_SETUP_CODE = "setup_code_hash"


class Outcome(Enum):
    OK = "ok"
    FAILED = "failed"
    THROTTLED = "throttled"
    TOTP_REQUIRED = "totp_required"


@dataclass(frozen=True, slots=True)
class LoginResult:
    outcome: Outcome
    user: User | None = None
    retry_after: float = 0.0


@dataclass(frozen=True, slots=True)
class Principal:
    """Who is calling, and what they may do."""

    user: User
    scopes: frozenset[Scope]
    via: Literal["session", "token"]
    session_hash: str | None = None
    #: An admin who must set up two-factor codes before doing anything else.
    must_enroll: bool = False


class Auth:
    def __init__(self, store: AuthStore, settings: AuthSettings) -> None:
        self.store = store
        self.settings = settings

    # -- first run -------------------------------------------------------------------------

    def setup_code(self) -> str | None:
        """While no account exists: a fresh one-time code for creating the first admin.

        It is printed to the server log only, so creating the admin needs access to
        the server, not merely to the port.
        """
        if self.store.has_users():
            self.store.set_meta(_SETUP_CODE, None)
            return None
        code = secrets.token_urlsafe(12)
        self.store.set_meta(_SETUP_CODE, digest(code))
        return code

    def first_run(self, code: str, username: str, password: str) -> User | str:
        """Create the first admin; returns the user or a reason for refusing."""
        expected = self.store.meta(_SETUP_CODE)
        if self.store.has_users() or expected is None:
            return "Recallo is already set up."
        if not secrets.compare_digest(digest(code.strip()), expected):
            return "The setup code is wrong. It is in the server log."
        user = self.create_user(username, password, "admin")
        if isinstance(user, User):
            self.store.set_meta(_SETUP_CODE, None)
        return user

    def create_user(self, username: str, password: str, role: Role) -> User | str:
        username = username.strip()
        if not (1 <= len(username) <= 64) or not username.isprintable() or " " in username:
            return "Use a user name of 1 to 64 characters without spaces."
        problem = passwords.password_problem(password, username, self.settings.password_min_length)
        if problem:
            return problem
        if self.store.user_by_name(username):
            return "That user name is taken."
        return self.store.add_user(username, passwords.hash_password(password), role)

    # -- sign-in ---------------------------------------------------------------------------

    def login(self, username: str, password: str, code: str, *, address: str) -> LoginResult:
        keys = (f"user:{username.strip().casefold()}", f"addr:{address}")
        now = self.store.clock()
        wait = max(self.store.blocked_until(k) for k in keys) - now
        if wait > 0:
            return LoginResult(Outcome.THROTTLED, retry_after=wait)
        user = self.store.user_by_name(username.strip())
        if not passwords.verify_password(user.password_hash if user else None, password):
            self._failed(keys)
            return LoginResult(Outcome.FAILED)
        assert user is not None
        if user.totp_enabled:
            if not code:
                return LoginResult(Outcome.TOTP_REQUIRED)
            if not self._second_factor(user, code):
                self._failed(keys)
                return LoginResult(Outcome.FAILED)
        for key in keys:
            self.store.clear_failures(key)
        if passwords.needs_rehash(user.password_hash):
            self.store.set_password(user.id, passwords.hash_password(password))
        return LoginResult(Outcome.OK, user=user)

    def _failed(self, keys: tuple[str, str]) -> None:
        user_key, address_key = keys
        self.store.record_failure(user_key, free=_FREE_PER_ACCOUNT, base=_BASE_WAIT, cap=_MAX_WAIT)
        self.store.record_failure(
            address_key, free=_FREE_PER_ADDRESS, base=_BASE_WAIT, cap=_MAX_WAIT
        )
        log.warning("failed sign-in", extra={"key": user_key})

    def _second_factor(self, user: User, code: str) -> bool:
        if user.totp_secret:
            counter = totp.verify(user.totp_secret, code, last_counter=user.totp_last)
            if counter is not None:
                self.store.set_totp_last(user.id, counter)
                return True
        hashed = digest(code.strip().lower())
        if hashed in user.recovery_hashes:
            self.store.set_recovery(user.id, [h for h in user.recovery_hashes if h != hashed])
            log.warning("recovery code used", extra={"user": user.username})
            return True
        return False

    # -- who is calling --------------------------------------------------------------------

    def from_session(self, session_id: str, *, local: bool) -> Principal | None:
        session = self.store.session(
            session_id,
            idle=self.settings.session_idle_days * DAY,
            max_age=self.settings.session_max_days * DAY,
        )
        user = self.store.user(session.user_id) if session else None
        if session is None or user is None:
            return None
        must_enroll = (
            self.settings.require_2fa_for_admins
            and user.role == "admin"
            and not user.totp_enabled
            and not local
        )
        return Principal(user, user.scopes, "session", session.id_hash, must_enroll)

    def from_token(self, value: str) -> Principal | None:
        token = self.store.token(value)
        user = self.store.user(token.user_id) if token else None
        if token is None or user is None:
            return None
        return Principal(user, token.scopes & user.scopes, "token")

    # -- two-factor setup ------------------------------------------------------------------

    def start_totp(self, user: User) -> str:
        """A new secret, stored but not active until a code from it is confirmed."""
        secret = totp.new_secret()
        self.store.set_totp(user.id, secret, enabled=False)
        return secret

    def enable_totp(self, user: User, code: str) -> list[str] | None:
        """Activate two-factor codes; returns fresh recovery codes, or None if the code is wrong."""
        current = self.store.user(user.id)
        if current is None or current.totp_secret is None:
            return None
        counter = totp.verify(current.totp_secret, code)
        if counter is None:
            return None
        self.store.set_totp(user.id, current.totp_secret, enabled=True)
        self.store.set_totp_last(user.id, counter)
        codes = totp.recovery_codes()
        self.store.set_recovery(user.id, [digest(c) for c in codes])
        return codes

    def disable_totp(self, user: User) -> None:
        self.store.set_totp(user.id, None, enabled=False)
        self.store.set_recovery(user.id, [])
