"""Home Assistant: what your smart home is made of, not its state history.

Indexes entities (name, entity id, area, device class, unit), automations with
their descriptions, scripts, scenes, and to-do lists with their items. Values
that change all the time (an entity's state, ``last_triggered``) are left out, so
the index only changes when the configuration does.

Use a long-lived access token (Profile → Security). Reads go through ``GET`` plus
two read-only ``POST`` calls: rendering a template (for area names) and
``todo.get_items`` with ``return_response``, which only returns items.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import Field

from recallo.health import Health
from recallo.sdk import HttpClient, HttpConnectorConfig, Item, SnapshotConnector

_AREAS = "{% for s in states %}{{ s.entity_id }}\t{{ area_name(s.entity_id) or '' }}\n{% endfor %}"
_SKIP_ATTRIBUTES = {"friendly_name", "id", "last_triggered", "current", "icon", "entity_picture"}


class HomeAssistantConfig(HttpConnectorConfig):
    poll_interval: int = Field(300, ge=5, description="Seconds between syncs.")
    exclude_domains: list[str] = Field(
        default_factory=lambda: ["update", "event", "button", "image", "camera", "device_tracker"],
        description="Entity domains that are not indexed.",
    )
    include_todo_items: bool = Field(True, description="Index the items of to-do lists.")


class HomeAssistantConnector(SnapshotConnector[HomeAssistantConfig]):
    name = "homeassistant"
    title = "Home Assistant"
    Config = HomeAssistantConfig
    default_ports = (8123,)

    @classmethod
    def detect(cls, http: HttpClient) -> bool:
        return bool(http.get_json("/manifest.json").get("name") == "Home Assistant")

    def snapshot(self) -> Iterator[Item]:
        states = self.http.get_json("/api/states")
        areas = self._areas()
        for entity in states:
            entity_id: str = entity["entity_id"]
            domain = entity_id.split(".", 1)[0]
            if domain in self.config.exclude_domains:
                continue
            yield self._item(entity, domain, areas.get(entity_id, ""))

    def health(self) -> Health:
        try:
            self.http.get_json("/api/")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                return Health.failing("Home Assistant rejected the long-lived access token.")
            return Health.failing(f"Home Assistant answered {exc.response.status_code}.")
        except httpx.HTTPError as exc:
            return Health.failing(f"Home Assistant at {self.config.url} is not reachable: {exc}")
        return Health.healthy()

    # -- helpers ---------------------------------------------------------------------------

    def _areas(self) -> dict[str, str]:
        try:
            text = self.http.post_readonly("/api/template", json={"template": _AREAS}).text
        except httpx.HTTPStatusError:
            self.log.warning("could not read areas; indexing without them")
            return {}
        pairs = (line.split("\t", 1) for line in text.splitlines() if "\t" in line)
        return {entity_id: area for entity_id, area in pairs if area}

    def _item(self, entity: dict[str, Any], domain: str, area: str) -> Item:
        entity_id: str = entity["entity_id"]
        attributes: dict[str, Any] = entity.get("attributes") or {}
        name = str(attributes.get("friendly_name") or entity_id)
        object_id = entity_id.split(".", 1)[1]
        lines = [entity_id]
        if domain == "automation" and (automation_id := attributes.get("id")):
            config = self._automation(str(automation_id))
            lines.append(str(config.get("description") or ""))
            url = f"{self.config.url}/config/automation/edit/{automation_id}"
        elif domain == "script":
            url = f"{self.config.url}/config/script/edit/{object_id}"
        elif domain == "scene" and (scene_id := attributes.get("id")):
            url = f"{self.config.url}/config/scene/edit/{scene_id}"
        elif domain == "todo":
            if self.config.include_todo_items:
                lines.extend(self._todo_items(entity_id))
            url = f"{self.config.url}/todo?entity_id={quote(entity_id)}"
        else:
            url = f"{self.config.url}/history?entity_id={quote(entity_id)}"
        for key in ("device_class", "unit_of_measurement"):
            if value := attributes.get(key):
                lines.append(f"{key.replace('_', ' ')}: {value}")
        extra: dict[str, str | int | float | bool] = {"domain": domain, "entity_id": entity_id}
        if area:
            extra["area"] = area
        return Item(
            id=entity_id,
            kind=domain if domain in ("automation", "script", "scene", "todo") else "entity",
            title=name,
            text="\n".join(line for line in lines if line),
            url=url,
            updated=_parse(entity.get("last_changed")),
            tags=[area] if area else [],
            extra=extra,
        )

    def _automation(self, automation_id: str) -> dict[str, Any]:
        try:
            config: dict[str, Any] = self.http.get_json(
                f"/api/config/automation/config/{automation_id}"
            )
        except httpx.HTTPStatusError:
            return {}  # automations from YAML packages have no editable config
        return config

    def _todo_items(self, entity_id: str) -> list[str]:
        response = self.http.post_readonly(
            "/api/services/todo/get_items",
            params={"return_response": ""},
            json={"entity_id": entity_id},
        ).json()
        items = response.get("service_response", {}).get(entity_id, {}).get("items", [])
        return [
            ("✓ " if i.get("status") == "completed" else "• ") + str(i.get("summary", ""))
            for i in items
        ]


def _parse(value: object) -> datetime:
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value).astimezone(UTC)
        except ValueError:
            pass
    return datetime(1970, 1, 1, tzinfo=UTC)
