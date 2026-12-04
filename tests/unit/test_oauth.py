"""Signing a source in with OAuth: PKCE, single-use state, token kept on the server only."""

import functools
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from findling import setup
from findling.connectors.registry import discover
from findling.crypto import SecretBox
from findling.oauth import OAuthFlows
from findling.runtime import Runtime
from findling.sources import SavedSources
from tests.fakes.gmail import CLIENT_ID, CLIENT_SECRET, REFRESH, FakeGmail

CALLBACK = "https://findling.example/api/v1/oauth/callback"


@pytest.fixture
def fake(runtime: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGmail:
    fake = FakeGmail()
    runtime.registry = discover()
    runtime.saved = SavedSources(tmp_path / "sources.json", SecretBox.generate())
    runtime.oauth = OAuthFlows(transport=fake.transport)
    checked = functools.partial(setup.check_connection, transport=fake.transport)
    monkeypatch.setattr(setup, "check_connection", checked)
    return fake


def start(client: TestClient, fake: FakeGmail, redirect_uri: str = CALLBACK) -> dict[str, str]:
    response = client.post(
        "/api/v1/oauth/start",
        json={
            "type": "gmail",
            "source": "mail",
            "settings": {
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
                "api_url": fake.base_url,
                "token_url": fake.token_url,
            },
            "redirect_uri": redirect_uri,
        },
    )
    assert response.status_code == 200, response.text
    query = parse_qs(urlsplit(response.json()["authorize_url"]).query)
    return {k: v[0] for k, v in query.items()}


def test_start_asks_google_for_read_only_mail_with_pkce(
    client: TestClient, fake: FakeGmail
) -> None:
    query = start(client, fake)
    assert query["scope"] == "https://www.googleapis.com/auth/gmail.readonly"
    assert query["code_challenge_method"] == "S256"
    assert query["code_challenge"]
    assert (query["access_type"], query["prompt"]) == ("offline", "consent")
    assert query["redirect_uri"] == CALLBACK
    assert CLIENT_SECRET not in str(query)


def test_the_callback_stores_the_refresh_token_encrypted_and_never_shows_it(
    client: TestClient, anonymous: TestClient, runtime: Runtime, fake: FakeGmail
) -> None:
    state = start(client, fake)["state"]
    fake.codes["code-1"] = "issued"
    # Google sends the browser back cross-site: no session cookie comes along.
    back = anonymous.get(f"/api/v1/oauth/callback?state={state}&code=code-1")
    assert back.status_code == 200
    assert "/setup?signed_in=mail" in back.text
    assert REFRESH not in back.text
    assert runtime.saved.load()["mail"]["settings"]["refresh_token"] == REFRESH
    assert REFRESH not in runtime.saved.path.read_text()
    assert CLIENT_SECRET not in runtime.saved.path.read_text()
    assert "mail" in runtime.connectors
    edit = client.get("/api/v1/sources/mail/settings").json()
    assert "refresh_token" not in edit["settings"]
    assert set(edit["secrets_set"]) == {"client_secret", "refresh_token"}

    again = anonymous.get(f"/api/v1/oauth/callback?state={state}&code=code-1")
    assert "sign_in_error" in again.text, "a state works once"


def test_an_unknown_state_saves_nothing(
    anonymous: TestClient, runtime: Runtime, fake: FakeGmail
) -> None:
    back = anonymous.get("/api/v1/oauth/callback?state=forged&code=code-1")
    assert "sign_in_error" in back.text
    assert runtime.saved.load() == {}


def test_without_https_the_admin_pastes_the_address_the_browser_ended_on(
    client: TestClient, runtime: Runtime, fake: FakeGmail
) -> None:
    state = start(client, fake, redirect_uri="http://127.0.0.1")["state"]
    fake.codes["code-2"] = "issued"
    response = client.post(
        "/api/v1/oauth/finish",
        json={"url": f"http://127.0.0.1/?state={state}&code=code-2&scope=x"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"source": "mail"}
    assert runtime.saved.load()["mail"]["settings"]["refresh_token"] == REFRESH


def test_only_signed_in_users_start_a_sign_in_and_redirects_are_checked(
    client: TestClient, anonymous: TestClient, fake: FakeGmail
) -> None:
    body = {"type": "gmail", "source": "mail", "settings": {}, "redirect_uri": CALLBACK}
    assert anonymous.post("/api/v1/oauth/start", json=body).status_code == 401
    elsewhere = {**body, "redirect_uri": "https://evil.example/steal"}
    assert client.post("/api/v1/oauth/start", json=elsewhere).status_code == 400
    assert client.post("/api/v1/oauth/start", json={**body, "type": "markdown"}).status_code == 404


def test_a_user_signs_in_their_own_mailbox_which_stays_private(
    client: TestClient, anonymous: TestClient, runtime: Runtime, fake: FakeGmail
) -> None:
    client.post("/api/v1/admin/users", json={"username": "kim", "password": "kim's long password"})
    with TestClient(client.app, headers={"X-Findling-CSRF": "1"}) as kim:
        kim.post("/api/v1/auth/login", json={"username": "kim", "password": "kim's long password"})
        response = kim.post(
            "/api/v1/oauth/start",
            json={
                "type": "gmail",
                "source": "kim_mail",
                "settings": {
                    "client_id": CLIENT_ID,
                    "client_secret": CLIENT_SECRET,
                    "api_url": "http://192.0.2.7/",  # only admins may point it elsewhere
                },
                "redirect_uri": CALLBACK,
            },
        )
        assert response.status_code == 200, response.text
        state = parse_qs(urlsplit(response.json()["authorize_url"]).query)["state"][0]
        fake.codes["code-3"] = "issued"
        assert (
            "signed_in=kim_mail"
            in anonymous.get(f"/api/v1/oauth/callback?state={state}&code=code-3").text
        )
        assert "api_url" not in runtime.saved.load()["kim_mail"]["settings"]
        kim_id = runtime.auth.store.user_by_name("kim")
        assert kim_id is not None
        access = runtime.auth.store.source_access()["kim_mail"]
        assert (access.owner_id, access.visibility) == (kim_id.id, "private")
        assert kim.get("/api/v1/sources/kim_mail/settings").status_code == 200
