"""In-memory fake of Homepage's service and bookmark lists. Invented data.

It answers like Homepage v1: top-level service groups may hold nested ``groups``,
widgets come along (with their secrets), a request whose Host isn't allowed gets
a 400, and an optional proxy in front asks for basic auth.
"""

import base64
from typing import Any

import httpx

from findling.testing import FakeService, route

#: What Homepage answers when the Host header isn't in HOMEPAGE_ALLOWED_HOSTS.
HOST_REFUSED = {"error": "Host validation failed. See logs for more details."}


class FakeHomepage(FakeService):
    base_url = "http://homepage.example:3000"

    def __init__(self) -> None:
        super().__init__()
        self.services: dict[str, list[dict[str, Any]]] = {
            "Dokumente": [
                {
                    "name": "Paperless",
                    "href": "http://paperless.example:8000",
                    "description": "Scans und Rechnungen",
                    # Invented credentials the connector must drop.
                    "siteMonitor": "http://mon:geheim@paperless.internal/up",  # privacy:allow
                    "widgets": [
                        {"type": "paperlessngx", "url": "http://x", "key": "widget-secret-1"}
                    ],
                },
                {"name": "Nextcloud", "href": "http://cloud.example", "description": "Dateien"},
            ],
            "Smart Home": [
                {
                    "name": "Home Assistant",
                    "href": "http://homeassistant.example:8123",
                    "description": "",
                    "ping": "homeassistant.internal",
                }
            ],
            "Intern": [{"name": "Uptime", "description": "no link, not indexed"}],
        }
        #: Nested groups: parent group name -> subgroup name -> services.
        self.subgroups: dict[str, dict[str, list[dict[str, Any]]]] = {
            "Smart Home": {
                "Licht": [
                    {
                        "name": "Zigbee",
                        "href": "http://zigbee.example:8080",
                        "description": "Lampen und Schalter",
                        "widgets": [{"type": "customapi", "password": "widget-secret-2"}],
                    }
                ]
            }
        }
        self.bookmarks: dict[str, list[dict[str, Any]]] = {
            "Docs": [{"name": "Proxmox wiki", "href": "http://wiki.example/proxmox", "abbr": "PX"}]
        }
        #: Host headers Homepage accepts; ``None`` accepts every host.
        self.allowed_hosts: set[str] | None = None
        #: ``(user, password)`` a proxy in front of Homepage asks for.
        self.basic_auth: tuple[str, str] | None = None
        #: A header ``(name, value)`` a proxy in front of Homepage asks for.
        self.required_header: tuple[str, str] | None = None

    def _refused(self, request: httpx.Request) -> httpx.Response | None:
        if self.basic_auth is not None:
            user, password = self.basic_auth
            expected = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
            if request.headers.get("Authorization") != expected:
                return httpx.Response(401, text="Unauthorized")
        if self.required_header is not None:
            name, value = self.required_header
            if request.headers.get(name) != value:
                return httpx.Response(403, text="Forbidden")
        if self.allowed_hosts is not None and request.headers["Host"] not in self.allowed_hosts:
            return httpx.Response(400, json=HOST_REFUSED)
        return None

    def _group(self, name: str, services: list[dict[str, Any]]) -> dict[str, Any]:
        nested = self.subgroups.get(name, {})
        return {
            "name": name,
            "services": services,
            "groups": [{"name": n, "services": s, "groups": []} for n, s in nested.items()],
        }

    @route("GET", r"/api/services")
    def list_services(self, request: httpx.Request) -> httpx.Response:
        if refused := self._refused(request):
            return refused
        groups = [self._group(g, s) for g, s in self.services.items()]
        return httpx.Response(200, json=groups)

    @route("GET", r"/api/bookmarks")
    def list_bookmarks(self, request: httpx.Request) -> httpx.Response:
        if refused := self._refused(request):
            return refused
        groups = [{"name": g, "bookmarks": b} for g, b in self.bookmarks.items()]
        return httpx.Response(200, json=groups)

    def entries(self) -> list[dict[str, Any]]:
        everything = [e for g in self.services.values() for e in g]
        everything += [e for sub in self.subgroups.values() for g in sub.values() for e in g]
        return everything + [b for g in self.bookmarks.values() for b in g]

    def serves(self, url: str) -> bool:
        # Deep links point at the services themselves, which this fake doesn't host.
        return any(url == e.get("href") for e in self.entries())
