"""In-memory fake of the Home Assistant REST API (states, automation config, todo). Invented."""

import json
from typing import Any

import httpx

from findling.testing import FakeService, route

TOKEN = "ha-test-long-lived-token"
WHEN = "2026-01-05T09:00:00+00:00"


class FakeHomeAssistant(FakeService):
    base_url = "http://homeassistant.example:8123"

    def __init__(self) -> None:
        super().__init__()
        self.states: dict[str, dict[str, Any]] = {}
        self.areas: dict[str, str] = {}
        self.devices: dict[str, str] = {}  # entity id -> device id
        self.automations: dict[str, dict[str, Any]] = {}
        self.todo: dict[str, list[dict[str, Any]]] = {}
        self.add(
            "light.kitchen_ceiling", "on", {"friendly_name": "Küche Deckenlicht"}, area="Küche"
        )
        self.add(
            "sensor.balcony_temperature",
            "4.5",
            {
                "friendly_name": "Balkon Temperatur",
                "unit_of_measurement": "°C",
                "device_class": "temperature",
            },
            area="Balkon",
        )
        self.add_automation(
            "1700000000001",
            "Nachtlicht Flur",
            "Schaltet das Flurlicht nachts bei Bewegung auf 10 %.",
        )
        self.add("todo.shopping", "2", {"friendly_name": "Einkaufsliste"})
        self.todo["todo.shopping"] = [
            {"summary": "Milch", "status": "needs_action"},
            {"summary": "Batterien AA", "status": "completed"},
        ]
        self.add("update.core", "off", {"friendly_name": "Core update"})

    def add(self, entity_id: str, state: str, attributes: dict[str, Any], area: str = "") -> str:
        self.states[entity_id] = {
            "entity_id": entity_id,
            "state": state,
            "attributes": attributes,
            "last_changed": WHEN,
            "last_updated": WHEN,
        }
        if area:
            self.areas[entity_id] = area
        return entity_id

    def add_automation(self, automation_id: str, alias: str, description: str) -> str:
        entity_id = "automation." + alias.lower().replace(" ", "_")
        self.automations[automation_id] = {
            "id": automation_id,
            "alias": alias,
            "description": description,
        }
        return self.add(entity_id, "on", {"friendly_name": alias, "id": automation_id})

    def rename(self, entity_id: str, name: str) -> None:
        self.states[entity_id]["attributes"]["friendly_name"] = name

    def flip(self, entity_id: str) -> None:
        """A state change: must not count as a change of what Findling indexes."""
        entity = self.states[entity_id]
        entity["state"] = "off" if entity["state"] == "on" else "on"
        entity["last_changed"] = entity["last_updated"] = "2026-01-05T10:00:00+00:00"

    def remove(self, entity_id: str) -> None:
        del self.states[entity_id]

    # -- the API --

    def _authorized(self, request: httpx.Request) -> bool:
        return bool(request.headers.get("Authorization") == f"Bearer {TOKEN}")

    @route("GET", r"/api/")
    def api_root(self, request: httpx.Request) -> httpx.Response:
        ok = self._authorized(request)
        return httpx.Response(200, json={"message": "API running."}) if ok else httpx.Response(401)

    @route("GET", r"/manifest.json")
    def manifest(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"name": "Home Assistant", "short_name": "Assistant"})

    @route("GET", r"/api/states")
    def get_states(self, request: httpx.Request) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        return httpx.Response(200, json=list(self.states.values()))

    @route("GET", r"/api/config/automation/config/(?P<automation_id>\w+)")
    def automation_config(self, request: httpx.Request, automation_id: str) -> httpx.Response:
        config = self.automations.get(automation_id)
        return httpx.Response(200, json=config) if config else httpx.Response(404)

    @route("POST", r"/api/template")
    def template(self, request: httpx.Request) -> httpx.Response:
        template = json.loads(request.content)["template"]
        assert "area_name" in template
        assert "device_id" in template
        lines = [f"{e}\t{self.areas.get(e, '')}\t{self.devices.get(e, '')}" for e in self.states]
        return httpx.Response(200, text="\n".join(lines))

    @route("POST", r"/api/services/todo/get_items")
    def todo_items(self, request: httpx.Request) -> httpx.Response:
        assert "return_response" in request.url.params
        entity_id = json.loads(request.content)["entity_id"]
        response = {entity_id: {"items": self.todo.get(entity_id, [])}}
        return httpx.Response(200, json={"changed_states": [], "service_response": response})

    # -- UI pages a deep link opens --

    @route("GET", r"/config/automation/edit/(?P<automation_id>\w+)")
    def automation_page(self, request: httpx.Request, automation_id: str) -> httpx.Response:
        return httpx.Response(200 if automation_id in self.automations else 404)

    @route("GET", r"/todo")
    def todo_page(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200 if request.url.params.get("entity_id") in self.states else 404)

    @route("GET", r"/config/(entities|devices/device/(?P<device_id>\w+))")
    def more_info(self, request: httpx.Request, device_id: str | None = None) -> httpx.Response:
        entity_id = request.url.params.get("more-info-entity-id")
        known = entity_id in self.states and device_id in (None, self.devices.get(entity_id))
        return httpx.Response(200 if known else 404)
