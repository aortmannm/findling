"""Workspaces: what they hold, who sees them, and searching or asking inside one."""

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from findling import workspaces
from findling.auth.store import SourceAccess
from findling.index.base import SearchFilters
from findling.index.meilisearch import filter_expression, item_key
from findling.runtime import Runtime
from findling.workspaces import Workspace, text_matches, text_passages
from tests.support import ListConnector
from tests.unit.test_ask import EchoAnswerer

URL = "/api/v1/workspaces"


@pytest.fixture
def items(client: TestClient, runtime: Runtime) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("cv/v2", "CV version two", date=datetime(2026, 2, 1, tzinfo=UTC))
    connector.put("mail", "Interview invitation", date=datetime(2026, 3, 1, tzinfo=UTC))
    connector.put("else", "CV of someone else")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)


def create(client: TestClient, **fields: str) -> dict[str, Any]:
    response = client.post(URL, json={"name": "Example Corp", **fields})
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


def add(client: TestClient, workspace: str, item_id: str, role: str = "other") -> Any:
    return client.put(
        f"{URL}/{workspace}/items", json={"source": "notes", "id": item_id, "role": role}
    )


def search(client: TestClient, **params: str) -> dict[str, Any]:
    response = client.get("/api/v1/search", params=params)
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()
    return found


def titles(found: dict[str, Any]) -> list[str]:
    return [h["title"] for h in found["hits"]]


def test_a_workspace_keeps_its_texts_items_and_searches(client: TestClient, items: None) -> None:
    made = create(client, job_url="https://jobs.example.com/1", job_ad="We need a baker.")
    url = f"{URL}/{made['id']}"
    assert client.put(url, json={"notes": "Friendly team"}).json()["job_ad"] == "We need a baker."
    assert add(client, made["id"], "cv/v2").status_code == 200
    add(client, made["id"], "cv/v2", role="cv")  # again: changes the role
    saved = {"name": "New mail", "params": "q=example&range=30d"}
    assert client.post(f"{url}/searches", json=saved).status_code == 201
    [listed] = client.get(URL).json()
    assert listed == client.get(url).json()
    assert listed["notes"] == "Friendly team"
    assert [(i["id"], i["role"], i["title"]) for i in listed["items"]] == [
        ("cv/v2", "cv", "CV version two")
    ]
    [kept] = listed["searches"]
    assert {k: kept[k] for k in saved} == saved
    client.delete(f"{url}/searches/{kept['id']}")
    emptied = client.delete(f"{url}/items", params={"source": "notes", "id": "cv/v2"}).json()
    assert (emptied["items"], emptied["searches"]) == ([], [])
    assert client.delete(url).status_code == 204
    assert client.get(URL).json() == []
    assert "CV version two" in titles(search(client, q="CV")), "the item itself stays"


def test_what_a_workspace_refuses(
    client: TestClient, items: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.post(URL, json={"name": "  "}).status_code == 422
    script = {"name": "x", "job_url": "javascript:alert(1)"}
    assert client.post(URL, json=script).status_code == 422
    made = create(client)["id"]
    assert add(client, made, "nothing-like-it").status_code == 404
    monkeypatch.setattr(workspaces, "MAX_ITEMS", 1)
    assert add(client, made, "mail").status_code == 200
    assert add(client, made, "cv/v2").status_code == 409
    assert add(client, made, "mail", role="email").status_code == 200, "not a new item"


def test_search_limited_to_a_workspace(client: TestClient, items: None) -> None:
    made = create(client, job_ad="Send your CV <b>now</b>.\nBaker wanted.")["id"]
    assert titles(search(client, workspace=made)) == [], "empty, not everything"
    add(client, made, "cv/v2")
    add(client, made, "mail")
    found = search(client, q="CV", workspace=made)
    assert titles(found) == ["CV version two"]
    assert found["filters"]["workspace"] == made
    assert found["workspace_matches"] == [
        {"part": "job_ad", "snippet": "Send your <mark>CV</mark> <b>now</b>. Baker wanted."}
    ]
    assert titles(search(client, workspace=made)) == ["Interview invitation", "CV version two"]
    ranged = search(client, q="CV", workspace=made, **{"from": "2026-01-01"})
    assert titles(ranged) == ["CV version two"]
    assert ranged["workspace_matches"] == [], "the job ad has no date"
    gone = client.get("/api/v1/search", params={"q": "CV", "workspace": "gone"})
    assert gone.status_code == 404


def test_ask_limited_to_a_workspace(client: TestClient, runtime: Runtime, items: None) -> None:
    made = create(client, notes="They bake CV-shaped bread.")["id"]
    add(client, made, "cv/v2")
    answerer = EchoAnswerer()
    runtime.answerer = answerer
    answer = client.post("/api/v1/ask", json={"question": "CV", "workspace": made})
    assert [p.title for p in answerer.seen] == ["Company notes", "CV version two"]
    first, second = json.loads(answer.text.splitlines()[0])["sources"]
    assert first["url"] == f"/workspaces/?id={made}"
    assert second["number"] == 2
    asked = client.post("/api/v1/ask", json={"question": "CV", "workspace": "gone"})
    assert asked.status_code == 404


def test_a_workspace_is_its_owners_alone(
    client: TestClient, anonymous: TestClient, runtime: Runtime, items: None
) -> None:
    made = create(client, notes="secret")["id"]
    add(client, made, "mail")
    url = f"{URL}/{made}"
    assert anonymous.get(URL).status_code == 401
    runtime.auth.create_user("bea", "bea's long password", "user")
    bea = anonymous
    login = {"username": "bea", "password": "bea's long password"}
    assert bea.post("/api/v1/auth/login", json=login).status_code == 200
    assert bea.get(URL).json() == []
    saved = {"name": "x", "params": "q=x"}
    refused = [
        bea.get(url),
        bea.put(url, json={"name": "mine"}),
        bea.delete(url),
        bea.put(f"{url}/items", json={"source": "notes", "id": "mail"}),
        bea.delete(f"{url}/items", params={"source": "notes", "id": "mail"}),
        bea.post(f"{url}/searches", json=saved),
        bea.get("/api/v1/search", params={"q": "secret", "workspace": made}),
    ]
    assert [r.status_code for r in refused] == [404] * len(refused)
    own = create(bea)["id"]
    hidden = bea.put(f"{URL}/{own}/items", json={"source": "notes", "id": "mail"})
    assert hidden.status_code == 404, "an item of a source bea may not see"
    assert "Interview" not in hidden.text


def test_items_of_a_source_no_longer_shared_are_hidden(
    client: TestClient, runtime: Runtime, items: None
) -> None:
    made = create(client)["id"]
    add(client, made, "mail")
    store = runtime.auth.store
    bea = store.add_user("bea", "x", "user")
    store.set_source_access(SourceAccess("notes", bea.id, "private"), actor_id=1, action="t")
    assert client.get(f"{URL}/{made}").json()["items"] == []
    assert titles(search(client, workspace=made)) == []


def test_api_tokens_read_but_never_change_workspaces(
    client: TestClient, anonymous: TestClient, runtime: Runtime
) -> None:
    made = create(client)["id"]
    body = {"name": "t", "scopes": ["search"], "password": "correct horse battery staple"}
    token = client.post("/api/v1/auth/tokens", json=body).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert [w["id"] for w in anonymous.get(URL, headers=headers).json()] == [made]
    assert anonymous.delete(f"{URL}/{made}", headers=headers).status_code == 403


def test_no_login_mode_has_workspaces_too(runtime: Runtime) -> None:
    store = runtime.auth.store.workspaces
    made = store.create(0, "Example Corp")  # the built-in user of no-login mode has no account
    assert store.put_item(made.id, 0, source="notes", item_id="a", role="cv", title="A")
    assert [w.name for w in store.list_for(0)] == ["Example Corp"]


def test_deleting_an_account_deletes_its_workspaces(runtime: Runtime) -> None:
    store = runtime.auth.store
    bea = store.add_user("bea", "x", "user")
    store.workspaces.create(bea.id, "Example Corp")
    store.delete_user(bea.id)
    assert store.workspaces.list_for(bea.id) == []


def test_the_index_filter_names_the_items() -> None:
    where = filter_expression(["notes"], SearchFilters(items={("notes", "a/b")}))
    assert where == f'source IN ["notes"] AND item_key IN ["{item_key("notes", "a/b")}"]'


def test_own_texts_match_on_every_word_and_ask_gets_the_best_part() -> None:
    long_ad = "Intro. " * 300 + "\n\nThe salary is 1.234 a month.\n\n" + "Outro. " * 300
    workspace = Workspace("w", "n", "", long_ad, "Founded by bakers", 0, 0)
    [(part, snippet)] = text_matches(workspace, "month SALARY")
    assert part == "job_ad"
    assert "<mark>salary</mark>" in snippet
    assert text_matches(workspace, "salary bakers") == [], "no single text has both words"
    assert text_matches(workspace, " ?! ") == []
    passages = dict(text_passages(workspace, "What is the salary?"))
    assert "1.234" in passages["job_ad"]
    assert passages["notes"] == "Founded by bakers", "small texts always come along"
