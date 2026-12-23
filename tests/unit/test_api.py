import threading
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from findling.api.app import create_app
from findling.connectors.registry import discover
from findling.index.meilisearch import MeilisearchError
from findling.offline import OfflineStore
from findling.runtime import Runtime
from findling.sdk import ConnectorConfig
from findling.sync import SyncReport
from tests.support import CountingEmbedder, ListConnector


def test_health_is_versioned_under_api_v1(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert client.get("/api/v1/openapi.json").status_code == 200


def test_status_reports_each_source(client: TestClient, runtime: Runtime) -> None:
    body = client.get("/api/v1/status").json()
    assert body["ok"] is True
    assert body["sources"] == [
        {
            "name": "notes",
            "type": "list",
            "label": "Notes",
            "saved": False,
            "enabled": True,
            "error": None,
            "has_originals": False,
            "progress": None,
            "last_sync": None,
            "last_error": None,
            "owner": "admin",
            "visibility": "private",
            "shared_with": [],
            "can_manage": True,
            "pinned": False,
        }
    ]
    runtime.last_reports["notes"] = SyncReport("notes", error="ConnectionError: down")
    body = client.get("/api/v1/status").json()
    assert body["ok"] is False
    assert body["sources"][0]["last_error"] == "ConnectionError: down"


def test_search_returns_hits_with_deep_links(client: TestClient, runtime: Runtime) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("a", "Federgabel Einstellungen.pdf")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    response = client.get("/api/v1/search", params={"q": "federgabel"})
    assert response.status_code == 200
    [hit] = response.json()["hits"]
    assert (hit["source"], hit["id"], hit["url"]) == ("notes", "a", "http://list.example/a")
    assert (hit["type_label"], hit["file_type"], hit["doc_type"]) == ("PDF", "PDF", None)
    assert hit["date"].startswith("2026-01-01"), "no date of its own: when it was updated"
    assert "embed;dur=" in response.headers["Server-Timing"]


def test_items_without_a_link_are_found_with_url_null(client: TestClient, runtime: Runtime) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.unlinked.add("m")
    connector.put("m", "Mietvertrag Wohnung")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    [hit] = client.get("/api/v1/search", params={"q": "mietvertrag"}).json()["hits"]
    assert (hit["id"], hit["url"], hit["app"]) == ("m", None, None)


def test_search_pages_through_every_match_with_totals(client: TestClient, runtime: Runtime) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    for n in range(25):
        connector.put(f"z{n}", f"Zelt {n}")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    first = client.get("/api/v1/search", params={"q": "zelt"}).json()
    assert (len(first["hits"]), first["has_more"]) == (20, True)
    assert (first["totals"], first["total"], first["total_is_lower_bound"]) == (
        {"notes": 25},
        25,
        False,
    )
    rest = client.get("/api/v1/search", params={"q": "zelt", "offset": 20}).json()
    assert (len(rest["hits"]), rest["has_more"], rest["offset"]) == (5, False, 20)
    ids = {h["id"] for h in (*first["hits"], *rest["hits"])}
    assert len(ids) == 25
    too_deep = client.get("/api/v1/search", params={"q": "zelt", "offset": 5000})
    assert too_deep.status_code == 422


def test_every_hit_has_a_score_in_range_that_never_rises(
    client: TestClient, runtime: Runtime
) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    # The test index scores 0.6 per occurrence, unsorted and above 1.
    for n, title in enumerate(["Zelt", "Zelt Zelt Zelt", "Zelt Zelt", "Zelt"]):
        connector.put(f"z{n}", title)
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    hits = client.get("/api/v1/search", params={"q": "zelt"}).json()["hits"]
    scores = [h["score"] for h in hits]
    assert len(scores) == 4
    assert all(isinstance(s, float) and 0 <= s <= 1 for s in scores)
    assert scores == sorted(scores, reverse=True)
    assert all(h["score_details"] is None for h in hits), "only with explain=true"
    explained = client.get("/api/v1/search", params={"q": "zelt", "explain": True}).json()
    assert all(h["score_details"] is not None for h in explained["hits"])


def test_search_does_not_wait_for_a_running_ingest_embedding(
    client: TestClient, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("a", "Federgabel Einstellungen.pdf")
    runtime.engine.pipeline.prepare()
    embedding, release = threading.Event(), threading.Event()
    embed_documents = runtime.embedder.embed_documents

    def slow_batch(texts: Sequence[str]) -> list[list[float]]:
        embedding.set()
        release.wait(timeout=10)
        return embed_documents(texts)

    monkeypatch.setattr(runtime.embedder, "embed_documents", slow_batch)
    sync = threading.Thread(target=runtime.engine.sync, args=("notes", connector))
    sync.start()
    try:
        assert embedding.wait(timeout=5)
        response = client.get("/api/v1/search", params={"q": "federgabel"})
        assert response.status_code == 200
        assert sync.is_alive(), "answered while the ingest batch still ran"
    finally:
        release.set()
        sync.join(timeout=5)


def test_empty_query_returns_nothing_without_embedding(
    client: TestClient, runtime: Runtime
) -> None:
    assert client.get("/api/v1/search", params={"q": "  "}).json()["hits"] == []


def test_webhooks_need_the_configured_secret(client: TestClient, runtime: Runtime) -> None:
    assert client.post("/api/v1/hooks/notes", json={}).status_code == 404  # not enabled
    connector = runtime.connectors["notes"]
    connector.config = ConnectorConfig(webhook_secret="hook-secret")
    assert client.post("/api/v1/hooks/notes", json={}).status_code == 403
    response = client.post(
        "/api/v1/hooks/notes", json={}, headers={"X-Findling-Secret": "hook-secret"}
    )
    assert response.status_code == 404  # ListConnector has no webhook support
    assert "no webhook support" in response.json()["error"]["message"]


def test_serves_the_built_web_app(runtime: Runtime, tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<title>Findling</title>")
    app = create_app(lambda: runtime, background_sync=False, web_dir=tmp_path)
    with TestClient(app) as client:
        assert "<title>Findling</title>" in client.get("/").text
        assert client.get("/api/v1/health").status_code == 200


def test_hashed_build_files_are_cached_for_good_and_pages_revalidated(
    runtime: Runtime, tmp_path: Path
) -> None:
    (tmp_path / "index.html").write_text("<title>Findling</title>")
    (tmp_path / "service-worker.js").write_text("// sw")
    (tmp_path / "_app" / "immutable").mkdir(parents=True)
    (tmp_path / "_app" / "immutable" / "app.abc123.js").write_text("let a = 1;\n" * 500)
    app = create_app(lambda: runtime, background_sync=False, web_dir=tmp_path)
    with TestClient(app) as client:
        script = client.get("/_app/immutable/app.abc123.js", headers={"Accept-Encoding": "gzip"})
        assert script.headers["Cache-Control"] == "public, max-age=31536000, immutable"
        assert script.headers["Content-Encoding"] == "gzip"
        assert client.get("/").headers["Cache-Control"] == "no-cache"
        assert client.get("/service-worker.js").headers["Cache-Control"] == "no-cache"


def test_search_says_when_the_index_is_not_ready(client: TestClient, runtime: Runtime) -> None:
    def broken(query: object) -> list[object]:
        raise MeilisearchError("Index `findling` not found.")

    runtime.index.search = broken  # type: ignore[method-assign,assignment]
    response = client.get("/api/v1/search", params={"q": "zelt"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "index_not_ready"
    assert "/api/v1/status" in response.json()["error"]["message"]


def test_setup_api_lists_types_and_checks_settings(client: TestClient) -> None:
    types = {t["type"]: t for t in client.get("/api/v1/connectors").json()}
    assert "url" in types["paperless"]["settings_schema"]["properties"]
    response = client.post(
        "/api/v1/connectors/paperless/check", json={"source": "docs", "settings": {}}
    )
    assert response.json()["ok"] is False
    assert "url: Field required" in response.json()["detail"]


def test_setup_api_can_be_switched_off(client: TestClient, runtime: Runtime) -> None:
    runtime.settings.setup_enabled = False
    assert client.get("/api/v1/connectors").status_code == 404


def test_offline_bundle_endpoint(client: TestClient, runtime: Runtime) -> None:
    assert client.get("/api/v1/offline/bundle").status_code == 404  # disabled
    runtime.offline = OfflineStore(runtime.state, CountingEmbedder("small"))
    runtime.engine.pipeline.offline = runtime.offline
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("a", "Packliste")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    runtime.offline.catch_up()
    body = client.get("/api/v1/offline/bundle").json()
    assert [i["title"] for i in body["items"]] == ["Packliste"]
    again = client.get(
        "/api/v1/offline/bundle", params={"since": body["seq"], "epoch": body["epoch"]}
    )
    assert again.json()["items"] == []
    assert client.get("/api/v1/offline/model/../state.sqlite").status_code == 404


def test_links_point_to_the_public_url_without_reindexing(
    client: TestClient, runtime: Runtime
) -> None:
    from findling.sdk import HttpConnectorConfig

    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("a", "Federgabel Einstellungen")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    # Any HTTP connector's config works; swap one in to set url and public_url.
    runtime.connectors["notes"].config = HttpConnectorConfig(
        url="http://list.example", public_url="https://list.example.com/"
    )
    [hit] = client.get("/api/v1/search", params={"q": "federgabel"}).json()["hits"]
    assert hit["url"] == "https://list.example.com/a"
    assert hit["app"] is None  # no app for this source


def test_the_retired_web_app_setting_still_loads_but_adds_no_app_link(
    client: TestClient, runtime: Runtime
) -> None:
    from findling.sdk import HttpConnectorConfig

    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("a", "Federgabel Einstellungen")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    connector.config = HttpConnectorConfig(
        url="http://list.example", public_url="https://list.example.com/", web_app=True
    )
    [hit] = client.get("/api/v1/search", params={"q": "federgabel"}).json()["hits"]
    # The phone's chosen browser hands links to installed web apps itself.
    assert hit["url"] == "https://list.example.com/a"
    assert hit["app"] is None


def test_hits_carry_the_app_link_of_sources_with_an_app(
    client: TestClient, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("a", "Federgabel Einstellungen")
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)
    monkeypatch.setattr(type(connector), "android_package", "org.example.notes")
    monkeypatch.setattr(connector, "app_url", lambda url: url.replace("http://", "notes://"))
    [hit] = client.get("/api/v1/search", params={"q": "federgabel"}).json()["hits"]
    assert hit["url"].startswith("http")  # the web address stays the link
    assert hit["app"] == {
        "url": hit["url"].replace("http://", "notes://"),
        "android_package": "org.example.notes",
    }


def test_scan_jobs_report_progress_and_can_be_cancelled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from findling import setup

    monkeypatch.setattr(setup, "SCANNER", setup.Scanner(port_open=lambda h, p, t: False))
    started = client.post("/api/v1/discover/jobs", json={"hosts": ["192.0.2.0/30"]}).json()
    assert started["total"] == 2
    job_id = started["id"]
    setup.SCANNER.wait(setup.SCANNER.get(job_id))  # type: ignore[arg-type]
    done = client.get(f"/api/v1/discover/jobs/{job_id}").json()
    assert (done["status"], done["checked"], done["found"]) == ("done", 2, [])
    assert client.delete(f"/api/v1/discover/jobs/{job_id}").status_code == 200
    assert client.get("/api/v1/discover/jobs/unknown").status_code == 404


def test_found_services_stay_listed_until_connected_or_dismissed(
    client: TestClient, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    from findling import setup
    from tests.fakes.immich import FakeImmich

    monkeypatch.setattr(
        setup,
        "SCANNER",
        setup.Scanner(
            transport=FakeImmich().transport,
            port_open=lambda host, port, timeout: (host, port) == ("192.0.2.2", 2283),
        ),
    )
    runtime.registry = discover()

    def scan() -> None:
        job = client.post("/api/v1/discover/jobs", json={"hosts": ["192.0.2.0/30"]}).json()
        setup.SCANNER.wait(setup.SCANNER.get(job["id"]))  # type: ignore[arg-type]

    scan()
    [found] = client.get("/api/v1/discover/found").json()
    assert (found["type"], found["url"], found["seen_in_last_scan"]) == (
        "immich",
        "http://192.0.2.2:2283",
        True,
    )

    monkeypatch.setattr(setup.SCANNER, "_port_open", lambda host, port, timeout: False)
    scan()
    [stale] = client.get("/api/v1/discover/found").json()
    assert stale["seen_in_last_scan"] is False, "kept, but marked as not seen recently"

    dismissed = client.post(
        "/api/v1/discover/found/dismiss", json={"type": "immich", "url": stale["url"]}
    )
    assert dismissed.status_code == 200
    assert client.get("/api/v1/discover/found").json() == []


def test_found_services_hide_connected_ones(client: TestClient, runtime: Runtime) -> None:
    from findling.connectors.homepage import HomepageConfig, HomepageConnector

    runtime.state.record_scan([("homepage", "http://192.0.2.9:3000")], 1.0)
    assert len(client.get("/api/v1/discover/found").json()) == 1
    runtime.connectors["home"] = HomepageConnector(HomepageConfig(url="http://192.0.2.9:3000/"))
    assert client.get("/api/v1/discover/found").json() == []


def test_search_filters_by_date_range_and_lists_a_range_newest_first(
    client: TestClient, runtime: Runtime
) -> None:
    connector = runtime.connectors["notes"]
    assert isinstance(connector, ListConnector)
    connector.put("old", "Zelt alt", date=datetime(2025, 6, 1, tzinfo=UTC))
    connector.put("new", "Zelt neu", date=datetime(2026, 3, 1, tzinfo=UTC))
    connector.put("undated", "Zelt ohne Datum", updated=datetime(1970, 1, 1, tzinfo=UTC))
    runtime.engine.pipeline.prepare()
    runtime.engine.sync("notes", connector)

    def ids(**params: str) -> list[str]:
        response = client.get("/api/v1/search", params=params)
        assert response.status_code == 200, response.text
        return [h["id"] for h in response.json()["hits"]]

    assert sorted(ids(q="zelt")) == ["new", "old", "undated"]
    assert ids(q="zelt", **{"from": "2026-01-01"}) == ["new"]
    assert sorted(ids(q="zelt", to="2026-01-01", undated="true")) == ["old", "undated"]
    assert ids(q="", **{"from": "2020-01-01"}) == ["new", "old"]
    body = client.get("/api/v1/search", params={"q": "zelt", "to": "2025-12-31"}).json()
    assert body["filters"] == {
        "sources": [],
        "from": None,
        "to": "2025-12-31T23:59:59.999999Z",
        "undated": False,
        "workspace": None,
    }
    inverted = {"q": "zelt", "from": "2026-02-01", "to": "2026-01-01"}
    refused = client.get("/api/v1/search", params=inverted)
    assert refused.status_code == 400
