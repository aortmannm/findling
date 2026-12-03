"""In-memory fake of Homepage's service and bookmark lists. Invented data."""

from typing import Any

import httpx

from findling.testing import FakeService, route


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
                },
                {"name": "Nextcloud", "href": "http://cloud.example", "description": "Dateien"},
            ],
            "Smart Home": [
                {
                    "name": "Home Assistant",
                    "href": "http://homeassistant.example:8123",
                    "description": "",
                }
            ],
            "Intern": [{"name": "Uptime", "description": "no link, not indexed"}],
        }
        self.bookmarks: dict[str, list[dict[str, Any]]] = {
            "Docs": [{"name": "Proxmox wiki", "href": "http://wiki.example/proxmox", "abbr": "PX"}]
        }

    @route("GET", r"/api/services")
    def list_services(self, request: httpx.Request) -> httpx.Response:
        groups = [{"name": g, "services": s} for g, s in self.services.items()]
        return httpx.Response(200, json=groups)

    @route("GET", r"/api/bookmarks")
    def list_bookmarks(self, request: httpx.Request) -> httpx.Response:
        groups = [{"name": g, "bookmarks": b} for g, b in self.bookmarks.items()]
        return httpx.Response(200, json=groups)

    def serves(self, url: str) -> bool:
        # Deep links point at the services themselves, which this fake doesn't host.
        return any(url == s.get("href") for g in self.services.values() for s in g) or any(
            url == b.get("href") for g in self.bookmarks.values() for b in g
        )
