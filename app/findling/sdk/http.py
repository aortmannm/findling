"""HTTP client for connectors: auth, retries with backoff, rate limits, pagination.

It is **read-only by design**: methods that could change something in the source
service are refused before a request is sent. Some APIs read via POST (search
endpoints, GraphQL queries); use :meth:`HttpClient.post_readonly` for those, which
makes the intent explicit and reviewable.
"""

import logging
import random
import threading
import time
from collections.abc import Callable, Generator, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

log = logging.getLogger("findling.http")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PROPFIND", "REPORT"})


class ReadOnlyViolationError(RuntimeError):
    """A connector tried to send a request that could change the source service."""


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    attempts: int = 4
    backoff: float = 0.5
    max_backoff: float = 30.0
    statuses: frozenset[int] = field(default_factory=lambda: frozenset({429, 500, 502, 503, 504}))

    def delay(self, attempt: int, retry_after: str | None) -> float:
        if retry_after is not None and retry_after.isdigit():
            return min(float(retry_after), self.max_backoff)
        base = min(self.backoff * 2.0**attempt, self.max_backoff)
        jitter: float = random.uniform(0.5, 1.0)  # noqa: S311 - jitter, not crypto
        return base * jitter


class HeaderAuth(httpx.Auth):
    """``Authorization: <scheme> <token>``, e.g. ``Token abc`` (Paperless) or ``Bearer abc``."""

    def __init__(self, token: str, scheme: str = "Bearer") -> None:
        self._value = f"{scheme} {token}"

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["Authorization"] = self._value
        yield request


class HttpClient:
    def __init__(
        self,
        base_url: str,
        *,
        auth: httpx.Auth | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float = 30.0,
        verify: bool = True,
        retry: RetryPolicy | None = None,
        max_rate: float | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_bytes: int | None = None,
        deadline: float | None = None,
    ) -> None:
        """``max_rate`` caps requests per second, to be gentle with small home servers.

        ``max_bytes`` and ``deadline`` (seconds per request, all of it) bound a
        response from an unknown server: one that streams forever or trickles.
        """
        self._client = httpx.Client(
            base_url=base_url,
            auth=auth,
            headers={"User-Agent": "Findling", **(headers or {})},
            timeout=timeout,
            verify=verify,
            transport=transport,
            follow_redirects=True,
        )
        self._retry = retry or RetryPolicy()
        self._interval = 1.0 / max_rate if max_rate else 0.0
        self._max_bytes = max_bytes
        self._deadline = deadline
        self._next_slot = 0.0
        self._lock = threading.Lock()
        self._sleep = sleep

    @property
    def base_url(self) -> str:
        return str(self._client.base_url)

    # -- requests ------------------------------------------------------------------------

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        if method.upper() not in SAFE_METHODS:
            raise ReadOnlyViolationError(
                f"{method} {url} refused: connectors are read-only. If this endpoint only "
                "reads, use post_readonly()."
            )
        return self._send(method, url, **kwargs)

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def get_json(self, url: str, **kwargs: Any) -> Any:
        return self.get(url, **kwargs).json()

    def post_readonly(self, url: str, **kwargs: Any) -> httpx.Response:
        """POST to an endpoint that only reads (search, GraphQL query, embeddings)."""
        return self._send("POST", url, **kwargs)

    def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        attempt = 0
        while True:
            self._throttle()
            try:
                response = self._request(method, url, **kwargs)
            except httpx.TransportError as exc:
                if attempt + 1 >= self._retry.attempts:
                    raise
                wait = self._retry.delay(attempt, None)
                log.warning(
                    "request failed, retrying", extra={"url": url, "error": str(exc), "wait": wait}
                )
            else:
                if (
                    response.status_code not in self._retry.statuses
                    or attempt + 1 >= self._retry.attempts
                ):
                    response.raise_for_status()
                    return response
                wait = self._retry.delay(attempt, response.headers.get("Retry-After"))
                log.warning(
                    "server busy, retrying",
                    extra={"url": url, "status": response.status_code, "wait": wait},
                )
            attempt += 1
            self._sleep(wait)

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        if self._max_bytes is None and self._deadline is None:
            return self._client.request(method, url, **kwargs)
        limit = self._max_bytes if self._max_bytes is not None else 1 << 62
        ends = time.monotonic() + (self._deadline if self._deadline is not None else 1e9)
        request = self._client.build_request(method, url, **kwargs)
        response = self._client.send(request, stream=True)
        try:
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > limit:
                    raise httpx.ReadError(f"response larger than {limit} bytes", request=request)
                if time.monotonic() > ends:
                    raise httpx.ReadTimeout("response took too long", request=request)
        finally:
            response.close()
        headers = {
            k: v
            for k, v in response.headers.items()
            if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")
        }
        return httpx.Response(
            response.status_code, headers=headers, content=bytes(body), request=request
        )

    def _throttle(self) -> None:
        if not self._interval:
            return
        with self._lock:
            now = time.monotonic()
            wait = self._next_slot - now
            self._next_slot = max(now, self._next_slot) + self._interval
        if wait > 0:
            self._sleep(wait)

    # -- pagination ----------------------------------------------------------------------

    def paginate(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        results: str = "results",
        next_key: str = "next",
    ) -> Iterator[Any]:
        """Follow ``next`` links in JSON pages (Django REST framework style, e.g. Paperless)."""
        page: Any = self.get_json(url, params=params)
        while True:
            yield from page[results]
            next_url = page.get(next_key)
            if not next_url:
                return
            page = self.get_json(next_url)

    def paginate_token(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        results: str = "items",
        token_param: str = "pageToken",  # noqa: S107 - a parameter name
        next_key: str = "nextPageToken",
    ) -> Iterator[Any]:
        """Follow page tokens (Google APIs and many others); a page without
        ``results`` counts as empty."""
        query = dict(params or {})
        while True:
            page: Any = self.get_json(url, params=query)
            yield from page.get(results) or []
            token = page.get(next_key)
            if not token:
                return
            query[token_param] = token

    def paginate_offset(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        page_size: int = 100,
        results: str | None = None,
        limit_param: str = "limit",
        offset_param: str = "offset",
    ) -> Iterator[Any]:
        """Page with ``limit``/``offset`` until a short page. ``results=None``: body is a list."""
        offset = 0
        while True:
            query = {**(params or {}), limit_param: page_size, offset_param: offset}
            body = self.get_json(url, params=query)
            batch = body if results is None else body[results]
            yield from batch
            if len(batch) < page_size:
                return
            offset += len(batch)

    def close(self) -> None:
        self._client.close()
