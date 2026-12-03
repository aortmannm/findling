import httpx
import pytest

from findling.sdk.http import HttpClient, ReadOnlyViolationError, RetryPolicy

BASE = "http://service.example"


def client(handler: httpx.MockTransport, **kwargs: object) -> tuple[HttpClient, list[float]]:
    sleeps: list[float] = []
    return HttpClient(BASE, transport=handler, sleep=sleeps.append, **kwargs), sleeps  # type: ignore[arg-type]


def recording(status: int, log: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        log.append(request.method)
        return httpx.Response(status)

    return httpx.MockTransport(handler)


def test_refuses_methods_that_could_write() -> None:
    sent: list[str] = []
    http, _ = client(recording(200, sent))
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(ReadOnlyViolationError):
            http.request(method, "/api/documents/1/")
    assert sent == []


def test_post_readonly_is_the_explicit_way_to_read_via_post() -> None:
    http, _ = client(httpx.MockTransport(lambda r: httpx.Response(200, json={"hits": []})))
    assert http.post_readonly("/api/search", json={"q": "x"}).json() == {"hits": []}


def test_retries_busy_server_and_honours_retry_after() -> None:
    answers = iter([httpx.Response(503, headers={"Retry-After": "7"}), httpx.Response(200)])
    http, sleeps = client(httpx.MockTransport(lambda r: next(answers)))
    assert http.get("/").status_code == 200
    assert sleeps == [7.0]


def test_gives_up_after_the_last_attempt() -> None:
    calls: list[str] = []
    http, sleeps = client(
        recording(502, calls),
        retry=RetryPolicy(attempts=3),
    )
    with pytest.raises(httpx.HTTPStatusError):
        http.get("/")
    assert len(calls) == 3
    assert len(sleeps) == 2


def test_retries_connection_errors() -> None:
    answers: list[httpx.Response | Exception] = [httpx.ConnectError("down"), httpx.Response(200)]

    def handler(request: httpx.Request) -> httpx.Response:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    http, sleeps = client(httpx.MockTransport(handler))
    assert http.get("/").status_code == 200
    assert len(sleeps) == 1


def test_client_errors_are_not_retried() -> None:
    calls: list[str] = []
    http, _ = client(recording(401, calls))
    with pytest.raises(httpx.HTTPStatusError):
        http.get("/")
    assert calls == ["GET"]


def test_paginate_follows_next_links() -> None:
    pages = {
        "1": {"results": [1, 2], "next": f"{BASE}/api/items/?page=2"},
        "2": {"results": [3], "next": None},
    }
    http, _ = client(
        httpx.MockTransport(
            lambda r: httpx.Response(200, json=pages[r.url.params.get("page", "1")])
        )
    )
    assert list(http.paginate("/api/items/")) == [1, 2, 3]


def test_paginate_offset_stops_at_a_short_page() -> None:
    rows = list(range(5))

    def handler(request: httpx.Request) -> httpx.Response:
        offset, limit = int(request.url.params["offset"]), int(request.url.params["limit"])
        return httpx.Response(200, json=rows[offset : offset + limit])

    http, _ = client(httpx.MockTransport(handler))
    assert list(http.paginate_offset("/api/rows", page_size=2)) == rows


def test_max_rate_spaces_requests_out() -> None:
    http, sleeps = client(httpx.MockTransport(lambda r: httpx.Response(200)), max_rate=2.0)
    for _ in range(3):
        http.get("/")
    assert len(sleeps) == 2
    # The fake sleep does not advance the clock, so the slots queue up 0.5 s apart.
    assert sleeps == pytest.approx([0.5, 1.0], abs=0.05)
