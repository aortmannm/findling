"""The login: first run, passwords, throttling, CSRF, sessions, 2FA, tokens, headers."""

import time
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from findling.api.app import create_app
from findling.auth import totp
from findling.runtime import Runtime
from tests.unit.conftest import ADMIN_PASSWORD

CSRF = {"X-Findling-CSRF": "1"}
REMOTE = ("203.0.113.5", 40000)  # documentation address: "somewhere on the internet"


def login(
    client: TestClient, username: str = "admin", password: str = ADMIN_PASSWORD, code: str = ""
) -> httpx.Response:
    response: httpx.Response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password, "code": code}
    )
    return response


@pytest.fixture
def remote(runtime: Runtime) -> Iterator[TestClient]:
    """A client on another host, behind a trusted TLS proxy."""
    runtime.auth.settings.trusted_proxies = ["198.51.100.1"]
    app = create_app(lambda: runtime, background_sync=False)
    headers = {**CSRF, "X-Forwarded-For": REMOTE[0], "X-Forwarded-Proto": "https"}
    with TestClient(
        app, client=("198.51.100.1", 443), headers=headers, base_url="https://findling.example"
    ) as client:
        yield client


# -- first run -----------------------------------------------------------------------------


# -- passwords and throttling -----------------------------------------------------------------


def test_everything_but_health_needs_a_sign_in(anonymous: TestClient) -> None:
    assert anonymous.get("/api/v1/health").json() == {
        "status": "ok",
        "version": anonymous.get("/api/v1/health").json()["version"],
    }
    for path in (
        "/api/v1/search?q=x",
        "/api/v1/status",
        "/api/v1/offline/bundle",
        "/api/v1/openapi.json",
        "/api/v1/connectors",
        "/api/v1/whatever",
    ):
        assert anonymous.get(path).status_code == 401, path


def test_wrong_passwords_are_throttled_with_backoff(
    runtime: Runtime, anonymous: TestClient
) -> None:
    runtime.auth.create_user("admin", ADMIN_PASSWORD, "admin")
    for _ in range(5):
        assert login(anonymous, password="wrong password!").status_code == 401
    blocked = login(anonymous, password="wrong password!")  # the 6th failure starts the wait
    assert blocked.status_code == 401
    throttled = login(anonymous)  # even the right password must wait now
    assert throttled.status_code == 429
    assert int(throttled.headers["Retry-After"]) >= 1


def test_unknown_users_and_wrong_passwords_look_the_same(
    runtime: Runtime, anonymous: TestClient
) -> None:
    runtime.auth.create_user("admin", ADMIN_PASSWORD, "admin")
    unknown = login(anonymous, username="nobody")
    wrong = login(anonymous, password="wrong password!")
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json()


def test_weak_passwords_are_refused(runtime: Runtime) -> None:
    assert runtime.auth.create_user("bob", "short", "user") == "Use at least 12 characters."
    assert runtime.auth.create_user("bob", "BOBBOBBOBBOB"[:3], "user") != "ok"
    assert "differ from the user name" in str(
        runtime.auth.create_user("bobbobbobbob", "BobBobBobBob", "user")
    )


def test_sign_in_over_plain_http_from_afar_is_refused(runtime: Runtime) -> None:
    runtime.auth.create_user("admin", ADMIN_PASSWORD, "admin")
    with TestClient(
        create_app(lambda: runtime, background_sync=False), client=REMOTE, headers=CSRF
    ) as client:
        assert login(client).status_code == 403
        assert client.get("/api/v1/auth/state").json()["needs_https"] is True
        runtime.auth.settings.allow_insecure_http = True  # e.g. inside a WireGuard VPN
        assert login(client).status_code == 200


# -- CSRF ----------------------------------------------------------------------------------


def test_cookie_requests_that_change_things_need_the_csrf_header(client: TestClient) -> None:
    no_header = client.post(
        "/api/v1/auth/tokens",
        json={"name": "x", "scopes": ["search"]},
        headers={"X-Findling-CSRF": ""},
    )
    assert no_header.status_code == 403
    foreign = client.post(
        "/api/v1/auth/tokens",
        json={"name": "x", "scopes": ["search"]},
        headers={"Origin": "https://evil.example"},
    )
    assert foreign.status_code == 403
    same = client.post(
        "/api/v1/auth/tokens",
        json={"name": "x", "scopes": ["search"]},
        headers={"Origin": "http://testserver"},
    )
    assert same.status_code == 200


def test_login_itself_is_csrf_protected(runtime: Runtime, anonymous: TestClient) -> None:
    runtime.auth.create_user("admin", ADMIN_PASSWORD, "admin")
    forged = anonymous.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": ADMIN_PASSWORD},
        headers={"X-Findling-CSRF": ""},
    )
    assert forged.status_code == 403


# -- sessions --------------------------------------------------------------------------------


def test_session_cookie_flags(remote: TestClient, runtime: Runtime) -> None:
    runtime.auth.create_user("admin", ADMIN_PASSWORD, "admin")
    runtime.auth.settings.require_2fa_for_admins = False
    response = login(remote)
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("__Host-findling_session=")
    for flag in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert flag.lower() in cookie.lower()


def test_sessions_can_be_listed_revoked_and_logged_out(
    client: TestClient, runtime: Runtime
) -> None:
    with TestClient(create_app(lambda: runtime, background_sync=False), headers=CSRF) as phone:
        assert login(phone).status_code == 200
        sessions = client.get("/api/v1/auth/sessions").json()
        assert len(sessions) == 2
        other = next(s for s in sessions if not s["current"])
        assert client.delete(f"/api/v1/auth/sessions/{other['id']}").status_code == 200
        assert phone.get("/api/v1/status").status_code == 401
    logout = client.post("/api/v1/auth/logout")
    assert logout.headers["Clear-Site-Data"] == '"cache", "storage"'
    assert client.get("/api/v1/status").status_code == 401


def test_sessions_expire_when_idle(client: TestClient, runtime: Runtime) -> None:
    now = time.time()
    runtime.auth.store.clock = lambda: now + 31 * 86400
    assert client.get("/api/v1/status").status_code == 401


def test_a_new_password_signs_out_other_devices(client: TestClient, runtime: Runtime) -> None:
    with TestClient(create_app(lambda: runtime, background_sync=False), headers=CSRF) as phone:
        login(phone)
        new = "a different long passphrase"
        assert (
            client.post(
                "/api/v1/auth/password", json={"current": ADMIN_PASSWORD, "new": new}
            ).status_code
            == 200
        )
        assert phone.get("/api/v1/status").status_code == 401
        assert client.get("/api/v1/status").status_code == 200


# -- two-factor codes ------------------------------------------------------------------------


def test_totp_setup_login_and_recovery_codes(
    client: TestClient, runtime: Runtime, anonymous: TestClient
) -> None:
    secret = client.post("/api/v1/auth/totp/start").json()["secret"]
    assert client.post("/api/v1/auth/totp/enable", json={"code": "000000"}).status_code == 400
    now_code = totp.code_at(secret, int(time.time() // 30))
    recovery = client.post("/api/v1/auth/totp/enable", json={"code": now_code}).json()[
        "recovery_codes"
    ]
    assert len(recovery) == 10

    assert login(anonymous).json()["error"]["code"] == "totp_required"
    assert login(anonymous, code=now_code).status_code == 401, "a code works only once"
    next_code = totp.code_at(secret, int(time.time() // 30) + 1)
    assert login(anonymous, code=next_code).status_code == 200
    anonymous.cookies.clear()
    assert login(anonymous, code=recovery[0]).status_code == 200
    anonymous.cookies.clear()
    assert login(anonymous, code=recovery[0]).status_code == 401, "recovery codes are single-use"


def test_admins_can_be_required_to_use_2fa_from_afar(remote: TestClient, runtime: Runtime) -> None:
    runtime.auth.create_user("admin", ADMIN_PASSWORD, "admin")
    runtime.auth.settings.require_2fa_for_admins = True
    assert login(remote).status_code == 200
    assert remote.get("/api/v1/auth/me").json()["must_enroll"] is True
    assert remote.get("/api/v1/status").status_code == 403
    assert remote.post("/api/v1/auth/totp/start").status_code == 200


def test_totp_uri_suits_authy_and_other_apps() -> None:
    uri = totp.uri("JBSWY3DPEHPK3PXP", "anna")
    assert uri.startswith("otpauth://totp/Findling:anna?")
    params = dict(p.split("=") for p in uri.split("?", 1)[1].split("&"))
    assert params == {
        "secret": "JBSWY3DPEHPK3PXP",
        "issuer": "Findling",
        "algorithm": "SHA1",
        "digits": "6",
        "period": "30",
    }


def test_totp_allows_one_step_of_clock_drift() -> None:
    secret = totp.new_secret()
    now = 1_800_000_000.0
    step = int(now // 30)
    assert totp.verify(secret, totp.code_at(secret, step - 1), now=now) == step - 1
    assert totp.verify(secret, totp.code_at(secret, step + 1), now=now) == step + 1
    assert totp.verify(secret, totp.code_at(secret, step + 2), now=now) is None


def test_totp_codes_follow_rfc_6238() -> None:
    # RFC 6238 test vector (SHA-1, T = 59 s), last six digits.
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert totp.code_at(secret, 59 // 30) == "287082"


# -- API tokens and roles --------------------------------------------------------------------


def test_api_tokens_are_scoped_hashed_and_revocable(
    client: TestClient, runtime: Runtime, anonymous: TestClient
) -> None:
    created = client.post("/api/v1/auth/tokens", json={"name": "cron", "scopes": ["search"]}).json()
    value = created["token"]
    assert value.startswith("rct_")
    bearer = {"Authorization": f"Bearer {value}"}
    assert anonymous.get("/api/v1/search", params={"q": "x"}, headers=bearer).status_code == 200
    assert anonymous.post("/api/v1/ask", json={"question": "x"}, headers=bearer).status_code == 403
    assert anonymous.get("/api/v1/connectors", headers=bearer).status_code == 403
    assert anonymous.get("/api/v1/auth/tokens", headers=bearer).status_code == 403, (
        "tokens can't mint tokens"
    )
    assert value not in str(runtime.auth.store.tokens(1))
    assert client.delete(f"/api/v1/auth/tokens/{created['id']}").status_code == 200
    assert anonymous.get("/api/v1/search", params={"q": "x"}, headers=bearer).status_code == 401


def test_plain_users_cannot_configure_findling(client: TestClient, runtime: Runtime) -> None:
    assert (
        client.post(
            "/api/v1/admin/users", json={"username": "kim", "password": "kim's long password"}
        ).status_code
        == 200
    )
    with TestClient(create_app(lambda: runtime, background_sync=False), headers=CSRF) as kim:
        assert login(kim, "kim", "kim's long password").status_code == 200
        assert kim.get("/api/v1/search", params={"q": "x"}).status_code == 200
        for path in ("/api/v1/admin/users", "/api/v1/openapi.json"):
            assert kim.get(path).status_code == 403, path
        # Users add their own sources, but only of types without a free address.
        offered = {c["type"] for c in kim.get("/api/v1/connectors").json()}
        assert offered == {"gmail", "gmail_imap"}
        assert kim.post("/api/v1/discover", json={"hosts": ["192.0.2.1"]}).status_code == 403
        assert (
            kim.post("/api/v1/auth/tokens", json={"name": "x", "scopes": ["admin"]}).status_code
            == 403
        )


# -- proxies and headers ---------------------------------------------------------------------


def test_forwarded_headers_count_only_from_trusted_proxies(runtime: Runtime) -> None:
    runtime.auth.create_user("admin", ADMIN_PASSWORD, "admin")
    spoofed = {**CSRF, "X-Forwarded-For": "127.0.0.1", "X-Forwarded-Proto": "https"}
    with TestClient(
        create_app(lambda: runtime, background_sync=False), client=REMOTE, headers=spoofed
    ) as client:
        assert login(client).status_code == 403, "a client can't claim to be local or on HTTPS"


def test_security_headers(remote: TestClient) -> None:
    headers = remote.get("/api/v1/health").headers
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Strict-Transport-Security"].startswith("max-age=")
