"""A base for in-memory fakes of a service's HTTP API.

Subclass it, keep the service's data in plain attributes, and mark handler methods
with :func:`route`. Pass ``fake.transport`` to the connector; every request is
recorded in ``fake.requests``.

    class FakeNotes(FakeService):
        @route("GET", r"/api/notes/(?P<note_id>\\d+)")
        def note(self, request: httpx.Request, note_id: str) -> httpx.Response:
            return httpx.Response(200, json=self.notes[int(note_id)])
"""

import inspect
import re
from collections.abc import Callable

import httpx

Handler = Callable[..., httpx.Response]

_ROUTE = "_findling_route"


def route(method: str, pattern: str) -> Callable[[Handler], Handler]:
    """Handle ``method`` on paths that fully match the regex ``pattern``.

    Named groups are passed to the handler as keyword arguments.
    """

    def mark(fn: Handler) -> Handler:
        setattr(fn, _ROUTE, (method.upper(), re.compile(pattern)))
        return fn

    return mark


class FakeService:
    base_url = "http://service.example"

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self._routes: list[tuple[str, re.Pattern[str], Handler]] = []
        for _, member in inspect.getmembers(self, inspect.ismethod):
            spec: tuple[str, re.Pattern[str]] | None = getattr(member, _ROUTE, None)
            if spec:
                self._routes.append((*spec, member))

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._dispatch(request)

    def _dispatch(self, request: httpx.Request) -> httpx.Response:
        for method, pattern, handler in self._routes:
            match = pattern.fullmatch(request.url.path)
            if match and method == request.method:
                return handler(request, **match.groupdict())
        return httpx.Response(
            404, json={"detail": f"fake has no route for {request.method} {request.url.path}"}
        )

    def serves(self, url: str) -> bool:
        """Whether a browser opening ``url`` would get the page (used for deep-link checks)."""
        if not url.startswith(self.base_url):
            return False
        return self._dispatch(httpx.Request("GET", url)).is_success
