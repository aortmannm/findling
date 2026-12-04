import pytest
from fastapi.testclient import TestClient

from findling.api.ratelimit import RateLimiter
from findling.runtime import Runtime
from findling.sdk import ConnectorConfig


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_a_burst_up_to_a_minutes_worth_passes_then_it_refills() -> None:
    clock = Clock()
    limiter = RateLimiter(clock)
    assert all(limiter.wait("a", 60) == 0 for _ in range(60))
    assert limiter.wait("a", 60) == pytest.approx(1.0), "one more needs a second"
    assert limiter.wait("b", 60) == 0, "callers are counted apart"
    clock.now = 1.0
    assert limiter.wait("a", 60) == 0


def test_zero_means_no_limit() -> None:
    limiter = RateLimiter(Clock())
    assert all(limiter.wait("a", 0) == 0 for _ in range(1000))


def test_search_over_the_limit_gets_429_with_retry_after(
    client: TestClient, runtime: Runtime
) -> None:
    runtime.settings.limits.search_per_minute = 2
    assert client.get("/api/v1/search", params={"q": "x"}).status_code == 200
    assert client.get("/api/v1/search", params={"q": "x"}).status_code == 200
    response = client.get("/api/v1/search", params={"q": "x"})
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "too_many_requests"
    assert int(response.headers["Retry-After"]) >= 1


def test_webhooks_are_limited_per_address(client: TestClient, runtime: Runtime) -> None:
    runtime.settings.limits.webhook_per_minute = 1
    runtime.connectors["notes"].config = ConnectorConfig(webhook_secret="hook-secret")
    headers = {"X-Findling-Secret": "wrong"}
    assert client.post("/api/v1/hooks/notes", json={}, headers=headers).status_code == 403
    assert client.post("/api/v1/hooks/notes", json={}, headers=headers).status_code == 429


def test_a_webhook_secret_in_the_url_still_works_but_warns(
    client: TestClient, runtime: Runtime, caplog: pytest.LogCaptureFixture
) -> None:
    runtime.connectors["notes"].config = ConnectorConfig(webhook_secret="hook-secret")
    response = client.post("/api/v1/hooks/notes?secret=hook-secret", json={})
    assert response.status_code == 404  # accepted; ListConnector has no webhook support
    assert "deprecated" in caplog.text
