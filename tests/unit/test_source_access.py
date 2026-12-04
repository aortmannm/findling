"""Who finds which source: private sources never reach another account."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from findling.api.app import create_app
from findling.auth.access import Pinned, SourceAccessPolicy, can_see
from findling.auth.service import Principal
from findling.auth.store import AuthStore, SourceAccess, User
from findling.config import ConnectorSection
from findling.offline import OfflineStore
from findling.runtime import Runtime
from tests.support import CountingEmbedder, ListConnector
from tests.unit.conftest import ADMIN_PASSWORD
from tests.unit.test_ask import EchoAnswerer

MARKER = "Zebrastreifenquittung"  # an invented word only the private source holds
BEA_PASSWORD = "another horse battery staple"


def user(user_id: int, role: str = "user") -> User:
    return User(user_id, f"u{user_id}", role, "", False, None, -1, ())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("visibility", "users", "viewer", "sees"),
    [
        ("private", (), 1, True),
        ("private", (), 2, False),
        ("users", (2,), 2, True),
        ("users", (2,), 3, False),
        ("everyone", (), 3, True),
    ],
)
def test_who_sees_a_source(
    visibility: str, users: tuple[int, ...], viewer: int, sees: bool
) -> None:
    access = SourceAccess("mail", 1, visibility, frozenset(users))  # type: ignore[arg-type]
    assert can_see(access, user(viewer)) is sees


def test_admins_dont_see_other_peoples_private_sources() -> None:
    assert not can_see(SourceAccess("mail", 1, "private"), user(2, "admin"))


def test_a_source_whose_owner_is_gone_is_seen_by_nobody() -> None:
    assert not can_see(SourceAccess("mail", None, "everyone"), user(1, "admin"))


def test_new_sources_go_private_to_the_first_admin_and_toml_pins_win() -> None:
    store = AuthStore(":memory:")
    policy = SourceAccessPolicy(store)
    assert policy.records({"notes": Pinned()}) == {}  # no account yet: nothing adopted
    admin = store.add_user("ada", "x", "admin")
    bea = store.add_user("bea", "x", "user")
    records = policy.records({"notes": Pinned(), "wiki": Pinned("bea", "everyone")})
    assert records["notes"] == SourceAccess("notes", admin.id, "private")
    assert records["wiki"] == SourceAccess("wiki", bea.id, "everyone")
    bea_principal = Principal(bea, frozenset({"search"}), "session")
    assert policy.visible(bea_principal, {"notes": Pinned(), "wiki": Pinned()}) == {"wiki"}
    [*_, adopted] = store.audit_log()
    assert adopted.action == "source.adopted"


def test_deleting_the_owner_hides_the_source() -> None:
    store = AuthStore(":memory:")
    store.add_user("ada", "x", "admin")
    bea = store.add_user("bea", "x", "user")
    store.set_source_access(SourceAccess("mail", bea.id, "everyone"), actor_id=1, action="t")
    store.delete_user(bea.id)
    assert store.source_access()["mail"].owner_id is None


@pytest.fixture
def two_accounts(runtime: Runtime) -> Iterator[tuple[TestClient, TestClient]]:
    """``ada`` (first admin, owns everything) and ``bea``; "notes" is shared with
    everyone, "mail" stays private and holds the marker."""
    mail = ListConnector()
    runtime.connectors["mail"] = mail
    notes = runtime.connectors["notes"]
    assert isinstance(notes, ListConnector)
    notes.put("n1", "Packliste Zelt")
    mail.put("m1", f"Rechnung {MARKER}")
    runtime.offline = OfflineStore(runtime.state, CountingEmbedder("small"))
    runtime.engine.pipeline.offline = runtime.offline
    runtime.engine.pipeline.prepare()
    runtime.answerer = EchoAnswerer()
    app = create_app(lambda: runtime, background_sync=False)
    headers = {"X-Findling-CSRF": "1"}
    with TestClient(app, headers=headers) as ada, TestClient(app, headers=headers) as bea:
        runtime.auth.create_user("ada", ADMIN_PASSWORD, "admin")
        runtime.auth.create_user("bea", BEA_PASSWORD, "user")
        for client, name, password in ((ada, "ada", ADMIN_PASSWORD), (bea, "bea", BEA_PASSWORD)):
            signed_in = client.post(
                "/api/v1/auth/login", json={"username": name, "password": password}
            )
            assert signed_in.status_code == 200, signed_in.text
        runtime.engine.sync("notes", notes)
        runtime.engine.sync("mail", mail)
        runtime.offline.catch_up()
        shared = ada.put("/api/v1/sources/notes/access", json={"visibility": "everyone"})
        assert shared.status_code == 200, shared.text
        yield ada, bea


def test_the_owner_finds_their_private_source(two_accounts: tuple[TestClient, TestClient]) -> None:
    ada, _ = two_accounts
    hits = ada.get("/api/v1/search", params={"q": MARKER}).json()["hits"]
    assert [h["source"] for h in hits] == ["mail"]


def test_no_route_hands_a_private_source_to_another_account(
    two_accounts: tuple[TestClient, TestClient],
) -> None:
    ada, bea = two_accounts
    answers = {
        "search": bea.get("/api/v1/search", params={"q": "Rechnung"}),
        "search in it": bea.get("/api/v1/search", params={"q": "Rechnung", "source": "mail"}),
        "ask": bea.post("/api/v1/ask", json={"question": "Rechnung"}),
        "ask in it": bea.post("/api/v1/ask", json={"question": "Rechnung", "sources": ["mail"]}),
        "status": bea.get("/api/v1/status"),
        "bundle": bea.get("/api/v1/offline/bundle"),
        "original": bea.get("/api/v1/items/mail/m1/original"),
        "settings": bea.get("/api/v1/sources/mail/settings"),
        "access": bea.put("/api/v1/sources/mail/access", json={"visibility": "everyone"}),
    }
    for route, response in answers.items():
        assert MARKER not in response.text, route
        assert '"mail"' not in response.text, route
    bundle = answers["bundle"].json()
    assert [i["title"] for i in bundle["items"]] == ["Packliste Zelt"]
    assert bundle["sources"] == ["notes"]
    assert [s["name"] for s in answers["status"].json()["sources"]] == ["notes"]
    # The shared source is found, and ada's own view still shows both.
    assert bea.get("/api/v1/search", params={"q": "Zelt"}).json()["hits"]
    assert {s["name"] for s in ada.get("/api/v1/status").json()["sources"]} == {"notes", "mail"}


def test_sharing_with_one_user_and_taking_it_back(
    two_accounts: tuple[TestClient, TestClient],
) -> None:
    ada, bea = two_accounts
    before = bea.get("/api/v1/offline/bundle").json()
    shared = ada.put(
        "/api/v1/sources/mail/access", json={"visibility": "users", "shared_with": ["bea"]}
    )
    status = {s["name"]: s for s in shared.json()["sources"]}
    assert status["mail"]["shared_with"] == ["bea"]
    assert bea.get("/api/v1/search", params={"q": MARKER}).json()["hits"]
    during = bea.get("/api/v1/offline/bundle").json()
    assert during["epoch"] != before["epoch"]
    assert any(MARKER in i["title"] for i in during["items"])
    ada.put("/api/v1/sources/mail/access", json={"visibility": "private"})
    assert bea.get("/api/v1/search", params={"q": MARKER}).json()["hits"] == []
    after = bea.get(
        "/api/v1/offline/bundle", params={"epoch": during["epoch"], "since": during["seq"]}
    ).json()
    assert after["epoch"] != during["epoch"], "the phone must start over without the mail"
    assert all(MARKER not in i["title"] for i in after["items"])


def test_only_admins_hand_a_source_to_someone_else(
    two_accounts: tuple[TestClient, TestClient], runtime: Runtime
) -> None:
    ada, _ = two_accounts
    moved = ada.put("/api/v1/sources/mail/access", json={"visibility": "private", "owner": "bea"})
    assert moved.status_code == 200
    mail = {s["name"]: s for s in moved.json()["sources"]}.get("mail")
    assert mail is not None, "admins still manage it"
    assert mail["owner"] == "bea"
    hits = ada.get("/api/v1/search", params={"q": MARKER}).json()["hits"]
    assert hits == [], "and no longer find it"
    actions = [e.action for e in runtime.auth.store.audit_log()]
    assert actions[0] == "source.access"


def test_the_bundle_names_its_user(two_accounts: tuple[TestClient, TestClient]) -> None:
    ada, bea = two_accounts
    assert (
        ada.get("/api/v1/offline/bundle").json()["user"]
        != (bea.get("/api/v1/offline/bundle").json()["user"])
    )


def test_toml_pinned_access_cant_be_changed_on_the_page(
    runtime: Runtime, client: TestClient
) -> None:
    runtime.settings.connectors["notes"] = ConnectorSection(type="list", visibility="everyone")
    assert client.get("/api/v1/status").json()["sources"][0]["pinned"] is True
    refused = client.put("/api/v1/sources/notes/access", json={"visibility": "private"})
    assert refused.status_code == 409
