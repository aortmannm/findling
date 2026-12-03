"""Immich: albums (name, description, dates) and named people.

The photos themselves are Immich's job: its smart search understands image
content far better than text search could. Findling makes albums and people
findable next to everything else and links into Immich.

Create an API key in Immich (Account Settings → API Keys) with just the
permissions ``album.read`` and ``person.read``.
"""

from collections.abc import Generator, Iterator
from datetime import UTC, datetime
from typing import Any

import httpx

from findling.health import Health
from findling.sdk import HttpClient, HttpConnectorConfig, Item, SnapshotConnector


class ImmichConfig(HttpConnectorConfig):
    pass


class _ApiKey(httpx.Auth):
    def __init__(self, key: str) -> None:
        self._key = key

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.headers["x-api-key"] = self._key
        yield request


class ImmichConnector(SnapshotConnector[ImmichConfig]):
    name = "immich"
    Config = ImmichConfig
    default_ports = (2283,)

    @classmethod
    def detect(cls, http: HttpClient) -> bool:
        return bool(http.get_json("/api/server/ping").get("res") == "pong")

    def auth(self) -> httpx.Auth | None:
        token = self.config.token
        return _ApiKey(token.get_secret_value()) if token else None

    def snapshot(self) -> Iterator[Item]:
        albums: dict[str, dict[str, Any]] = {}
        for shared in ("false", "true"):
            for album in self.http.get_json("/api/albums", params={"shared": shared}):
                albums[album["id"]] = album
        for album in albums.values():
            yield self._album(album)
        people = self.http.get_json("/api/people", params={"withHidden": "false"})
        for person in people.get("people", []):
            if person.get("name") and not person.get("isHidden"):
                yield Item(
                    id=f"person:{person['id']}",
                    kind="person",
                    title=person["name"],
                    text="",
                    url=f"{self.config.url}/people/{person['id']}",
                    updated=_parse(person.get("updatedAt")),
                )

    def public_url_hint(self) -> str | None:
        """Immich's "External domain" setting (Administration → Server settings)."""
        try:
            domain = self.http.get_json("/api/server/config").get("externalDomain")
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        return str(domain).rstrip("/") if domain else None

    def health(self) -> Health:
        # Uses only what indexing needs, so a key scoped to album.read + person.read works.
        try:
            self.http.get_json("/api/albums", params={"shared": "false"})
            self.http.get_json("/api/people", params={"withHidden": "false", "size": 1})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                return Health.failing("Immich rejected the API key.")
            if exc.response.status_code == 403:
                return Health.failing(
                    "The API key lacks a permission: give it album.read and person.read."
                )
            return Health.failing(f"Immich answered {exc.response.status_code}.")
        except httpx.HTTPError as exc:
            return Health.failing(f"Immich at {self.config.url} is not reachable: {exc}")
        return Health.healthy()

    def _album(self, album: dict[str, Any]) -> Item:
        start, end = album.get("startDate"), album.get("endDate")
        dates = " to ".join(str(d)[:10] for d in (start, end) if d)
        text = "\n".join(
            part
            for part in (
                album.get("description") or "",
                dates,
                f"{album.get('assetCount', 0)} photos",
            )
            if part
        )
        return Item(
            id=f"album:{album['id']}",
            kind="album",
            title=album.get("albumName") or "Untitled album",
            text=text,
            url=f"{self.config.url}/albums/{album['id']}",
            updated=_parse(album.get("updatedAt")),
            extra={"photos": int(album.get("assetCount") or 0)},
            date=_parse(start) if start else None,  # the first photo's day
        )


def _parse(value: object) -> datetime:
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
        except ValueError:
            pass
    return datetime(1970, 1, 1, tzinfo=UTC)
