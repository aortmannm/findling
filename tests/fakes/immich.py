"""In-memory fake of the Immich API (albums and people). Invented data."""

from typing import Any

import httpx

from findling.testing import FakeService, route

API_KEY = "immich-test-api-key"


class FakeImmich(FakeService):
    base_url = "http://immich.example:2283"

    def __init__(self, scopes: frozenset[str] = frozenset({"album.read", "person.read"})) -> None:
        super().__init__()
        self.scopes = scopes  # what the API key may do, like Immich's scoped keys
        self.albums: dict[str, dict[str, Any]] = {}
        self.shared: set[str] = set()
        self.people: dict[str, dict[str, Any]] = {}
        self.add_album("Norwegen 2025", "Fähre, Fjorde, Trolltunga", assets=412)
        self.add_album("Garten", "", assets=37, shared=True)
        self.add_person("Erika Musterfrau")
        self.add_person("")  # unnamed face cluster: not indexed

    def add_album(self, name: str, description: str, assets: int = 1, shared: bool = False) -> str:
        album_id = f"a0000000-0000-0000-0000-{len(self.albums) + 1:012d}"
        self.albums[album_id] = {
            "id": album_id,
            "albumName": name,
            "description": description,
            "assetCount": assets,
            "startDate": "2025-06-01T08:00:00.000Z",
            "endDate": "2025-06-14T19:00:00.000Z",
            "updatedAt": "2026-01-05T09:00:00.000Z",
        }
        if shared:
            self.shared.add(album_id)
        return album_id

    def add_person(self, name: str) -> str:
        person_id = f"b0000000-0000-0000-0000-{len(self.people) + 1:012d}"
        self.people[person_id] = {
            "id": person_id,
            "name": name,
            "isHidden": False,
            "updatedAt": "2026-01-05T09:00:00.000Z",
        }
        return person_id

    def _authorized(self, request: httpx.Request) -> bool:
        return bool(request.headers.get("x-api-key") == API_KEY)

    @route("GET", r"/api/users/me")
    def me(self, request: httpx.Request) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        ok = "user.read" in self.scopes
        return httpx.Response(200, json={"name": "findling"}) if ok else httpx.Response(403)

    @route("GET", r"/api/server/ping")
    def ping(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"res": "pong"})

    @route("GET", r"/api/server/config")
    def server_config(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"externalDomain": "https://photos.example.com"})

    @route("GET", r"/api/albums")
    def list_albums(self, request: httpx.Request) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        if "album.read" not in self.scopes:
            return httpx.Response(403)
        shared = request.url.params.get("shared") == "true"
        rows = [a for i, a in self.albums.items() if (i in self.shared) == shared]
        return httpx.Response(200, json=rows)

    @route("GET", r"/api/people")
    def list_people(self, request: httpx.Request) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        if "person.read" not in self.scopes:
            return httpx.Response(403)
        people = list(self.people.values())
        return httpx.Response(200, json={"people": people, "total": len(people), "hidden": 0})

    @route("GET", r"/(?P<kind>albums|people)/(?P<item_id>[\w-]+)")
    def page(self, request: httpx.Request, kind: str, item_id: str) -> httpx.Response:
        table = self.albums if kind == "albums" else self.people
        return httpx.Response(200 if item_id in table else 404)
