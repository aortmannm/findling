"""Homepage (gethomepage.dev): your services and bookmarks as search results.

Typing "paperless" finds Paperless itself, not only documents in it. Reads the
same service and bookmark lists the Homepage dashboard shows.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import httpx

from findling.health import Health
from findling.sdk import HttpConnectorConfig, Item, SnapshotConnector

#: Homepage has no times at all: the epoch as ``updated`` and no ``date``, so search
#: shows no date for these items instead of 1970.
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class HomepageConfig(HttpConnectorConfig):
    pass


class HomepageConnector(SnapshotConnector[HomepageConfig]):
    name = "homepage"
    Config = HomepageConfig

    def snapshot(self) -> Iterator[Item]:
        for group in self.http.get_json("/api/services"):
            yield from self._entries(group, group.get("services") or [], kind="service")
        for group in self.http.get_json("/api/bookmarks"):
            yield from self._entries(group, group.get("bookmarks") or [], kind="bookmark")

    def health(self) -> Health:
        try:
            self.http.get_json("/api/services")
        except httpx.HTTPError as exc:
            return Health.failing(f"Homepage at {self.config.url} did not list services: {exc}")
        return Health.healthy()

    def _entries(
        self, group: dict[str, Any], entries: list[dict[str, Any]], *, kind: str
    ) -> Iterator[Item]:
        group_name = str(group.get("name") or "")
        for entry in entries:
            href = entry.get("href")
            name = entry.get("name")
            if not (href and name and str(href).startswith(("http://", "https://"))):
                continue
            yield Item(
                id=f"{kind}:{group_name}/{name}",
                kind=kind,
                title=str(name),
                text="\n".join(p for p in (str(entry.get("description") or ""), group_name) if p),
                url=str(href),
                updated=_EPOCH,
                tags=[group_name] if group_name else [],
            )
