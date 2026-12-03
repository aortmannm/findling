"""The first-start wizard and the access modes: accounts, or no login on private networks."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from findling.api.app import create_app
from findling.auth.settings import EVERYONE, AuthSettings
from findling.runtime import Runtime
from tests.unit.conftest import ADMIN_PASSWORD

CSRF = {"X-Findling-CSRF": "1"}
PUBLIC = ("203.0.113.5", 40000)  # documentation address standing in for the internet
HOME = ("192.168.1.20", 40000)  # privacy:allow - a standard private range, not an address
TAILNET = ("100.101.102.103", 40000)


def client_at(runtime: Runtime, address: tuple[str, int], **headers: str) -> TestClient:
    app = create_app(lambda: runtime, background_sync=False)
    # HTTPS, as through a TLS proxy: accounts mode refuses plain HTTP from afar.
    return TestClient(
        app, client=address, headers={**CSRF, **headers}, base_url="https://findling.example"
    )


@pytest.fixture
def home(runtime: Runtime) -> Iterator[TestClient]:
    with client_at(runtime, HOME) as client:
        yield client


def configure(client: TestClient, **body: str) -> int:
    status: int = client.post("/api/v1/auth/configure", json=body).status_code
    return status


def test_nothing_works_before_the_wizard(home: TestClient) -> None:
    assert home.get("/api/v1/auth/state").json()["mode"] is None
    assert home.get("/api/v1/search", params={"q": "x"}).status_code == 401


def test_a_private_first_visitor_sets_up_findling_then_the_wizard_closes(
    home: TestClient,
) -> None:
    """No code from the home network; afterwards changes need an admin or a code."""
    assert home.get("/api/v1/auth/state").json()["setup_code_required"] is False
    assert configure(home, mode="accounts", username="anna", password=ADMIN_PASSWORD) == 200
    home.cookies.clear()
    assert configure(home, mode="open") == 403
    assert configure(home, mode="accounts", username="mallory", password=ADMIN_PASSWORD) == 403


def test_a_first_visitor_from_the_internet_needs_the_setup_code(runtime: Runtime) -> None:
    with client_at(runtime, PUBLIC) as stranger:
        code = runtime.auth.setup_code()  # as printed to the log at start
        assert code
        assert stranger.get("/api/v1/auth/state").json()["setup_code_required"] is True
        account = {"mode": "accounts", "username": "mallory", "password": ADMIN_PASSWORD}
        assert configure(stranger, **account) == 403
        assert configure(stranger, **account, code="guessed") == 403
        assert configure(stranger, **account, code=code) == 200
    assert runtime.auth.mode == "accounts"


@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Real-IP", "Forwarded"])
def test_an_untrusted_proxy_on_the_home_network_does_not_count_as_private(
    runtime: Runtime, header: str
) -> None:
    """A reverse proxy not in trusted_proxies may forward anyone from the internet."""
    with client_at(runtime, HOME, **{header: PUBLIC[0]}) as proxied:
        assert proxied.get("/api/v1/auth/state").json()["setup_code_required"] is True
        assert configure(proxied, mode="open") == 403


def test_a_trusted_proxy_passes_on_where_the_client_is(runtime: Runtime) -> None:
    runtime.auth.settings.trusted_proxies = [HOME[0]]
    with client_at(runtime, HOME, **{"X-Forwarded-For": PUBLIC[0]}) as stranger:
        assert stranger.get("/api/v1/auth/state").json()["setup_code_required"] is True
    with client_at(runtime, HOME, **{"X-Forwarded-For": TAILNET[0]}) as tailnet:
        assert tailnet.get("/api/v1/auth/state").json()["setup_code_required"] is False


def test_a_setup_code_can_be_required_from_private_networks_too(
    runtime: Runtime, home: TestClient
) -> None:
    runtime.auth.settings.require_setup_code = True
    code = runtime.auth.setup_code()
    assert code
    assert home.get("/api/v1/auth/state").json()["setup_code_required"] is True
    assert configure(home, mode="open") == 403
    assert configure(home, mode="open", code="guessed") == 403
    assert configure(home, mode="open", code=code) == 200
    assert configure(home, mode="accounts", code=code) == 403, "a code works once"


def test_no_login_mode_can_serve_everyone_if_the_owner_says_so(
    runtime: Runtime, home: TestClient
) -> None:
    assert configure(home, mode="open") == 200
    runtime.auth.settings.open_networks = list(EVERYONE)
    assert home.get("/api/v1/search", params={"q": "x"}).status_code == 200
    assert home.get("/api/v1/connectors").status_code == 200
    with client_at(runtime, PUBLIC) as anyone:
        assert anyone.get("/api/v1/status").status_code == 200
        assert anyone.get("/api/v1/auth/sessions").status_code == 404  # no accounts
    with client_at(runtime, HOME, **{"X-Forwarded-For": PUBLIC[0]}) as proxied:
        assert proxied.get("/api/v1/status").status_code == 200


def test_no_login_mode_answers_private_networks_only_by_default(
    runtime: Runtime, home: TestClient
) -> None:
    assert configure(home, mode="open") == 200
    assert home.get("/api/v1/status").status_code == 200
    with client_at(runtime, TAILNET) as tailnet:
        assert tailnet.get("/api/v1/status").status_code == 200
    with client_at(runtime, PUBLIC) as stranger:
        for path in ("/api/v1/search?q=x", "/api/v1/status", "/"):
            assert stranger.get(path).status_code == 403, path
        assert stranger.get("/api/v1/health").status_code == 200
    with client_at(runtime, PUBLIC, **{"X-Forwarded-For": HOME[0]}) as spoofer:
        assert spoofer.get("/api/v1/status").status_code == 403, "untrusted forwarded header"
    with client_at(runtime, HOME, **{"X-Forwarded-For": PUBLIC[0]}) as untrusted_proxy:
        assert untrusted_proxy.get("/api/v1/status").status_code == 403, "client unknown"
    runtime.auth.settings.trusted_proxies = ["203.0.113.5"]  # now it *is* our proxy
    with client_at(runtime, PUBLIC, **{"X-Forwarded-For": HOME[0]}) as proxied:
        assert proxied.get("/api/v1/status").status_code == 200


def test_changing_the_mode_without_login_needs_a_new_setup_code(
    runtime: Runtime, home: TestClient
) -> None:
    configure(home, mode="open")
    assert configure(home, mode="accounts", username="anna", password=ADMIN_PASSWORD) == 403
    fresh = runtime.auth.new_setup_code()  # `findling auth setup-code` on the server
    assert (
        configure(home, mode="accounts", code=fresh, username="anna", password=ADMIN_PASSWORD)
        == 200
    )
    assert home.get("/api/v1/auth/me").json()["username"] == "anna"
    assert runtime.auth.mode == "accounts"


def test_password_paths_create_the_admin_and_sign_in(runtime: Runtime, home: TestClient) -> None:
    assert configure(home, mode="accounts", username="anna", password="short") == 400
    assert configure(home, mode="accounts", username="anna", password=ADMIN_PASSWORD) == 200
    me = home.get("/api/v1/auth/me").json()
    assert (me["username"], me["role"]) == ("anna", "admin")
    assert home.post("/api/v1/auth/totp/start").status_code == 200, "2FA can be set up next"


def test_a_signed_in_admin_can_switch_off_login_with_the_password(
    client: TestClient, runtime: Runtime
) -> None:
    assert configure(client, mode="open", current_password="wrong password!") == 403
    assert configure(client, mode="open", current_password=ADMIN_PASSWORD) == 200
    assert runtime.auth.mode == "open"


def test_a_mode_fixed_in_the_config_cannot_be_changed(runtime: Runtime, home: TestClient) -> None:
    runtime.auth.settings.mode = "open"
    assert home.get("/api/v1/auth/state").json()["mode_fixed"] is True
    code = runtime.auth.new_setup_code()
    assert (
        configure(home, mode="accounts", code=code, username="anna", password=ADMIN_PASSWORD) == 400
    )


@pytest.mark.parametrize("networks", [[], ["not-a-network"]])
def test_open_networks_must_name_real_networks(networks: list[str]) -> None:
    with pytest.raises(ValidationError):
        AuthSettings(open_networks=networks)
