"""Home Assistant connector: conformance plus config-not-state behaviour."""

from findling.connectors.homeassistant import HomeAssistantConfig, HomeAssistantConnector
from findling.sdk import Checkpoint, Item
from findling.testing import ConnectorConformance
from tests.fakes.homeassistant import TOKEN, FakeHomeAssistant


def make(fake: FakeHomeAssistant) -> HomeAssistantConnector:
    config = HomeAssistantConfig.model_validate({"url": fake.base_url, "token": TOKEN})
    return HomeAssistantConnector(config, transport=fake.transport)


class TestHomeAssistantConformance(ConnectorConformance):
    readonly_posts = frozenset({"/api/template", "/api/services/todo/get_items"})

    def make_fake(self) -> FakeHomeAssistant:
        return FakeHomeAssistant()

    def make_connector(self, fake: FakeHomeAssistant) -> HomeAssistantConnector:
        return make(fake)

    def add_item(self, fake: FakeHomeAssistant) -> str:
        return fake.add("switch.garden_pump", "off", {"friendly_name": "Gartenpumpe"})

    def change_item(self, fake: FakeHomeAssistant, item_id: str) -> None:
        fake.rename(item_id, "Neuer Name")

    def delete_item(self, fake: FakeHomeAssistant, item_id: str) -> None:
        fake.remove(item_id)


def snapshot(fake: FakeHomeAssistant) -> dict[str, Item]:
    return {e.id: e for e in make(fake).full_sync() if isinstance(e, Item)}


def test_indexes_config_with_areas_and_descriptions() -> None:
    items = snapshot(FakeHomeAssistant())
    light = items["light.kitchen_ceiling"]
    assert (light.title, light.tags, light.kind) == ("Küche Deckenlicht", ["Küche"], "entity")
    automation = items["automation.nachtlicht_flur"]
    assert "Flurlicht nachts" in automation.text
    assert (automation.url or "").endswith("/config/automation/edit/1700000000001")
    assert "°C" in items["sensor.balcony_temperature"].text
    assert "update.core" not in items


def test_entities_open_their_more_info_dialog_on_the_device_page() -> None:
    fake = FakeHomeAssistant()
    fake.devices["light.kitchen_ceiling"] = "a1b2c3"
    items = snapshot(fake)
    assert items["light.kitchen_ceiling"].url == (
        f"{fake.base_url}/config/devices/device/a1b2c3?more-info-entity-id=light.kitchen_ceiling"
    )
    assert items["sensor.balcony_temperature"].url == (  # no device: the entities list
        f"{fake.base_url}/config/entities?more-info-entity-id=sensor.balcony_temperature"
    )
    assert items["todo.shopping"].url == f"{fake.base_url}/todo?entity_id=todo.shopping"


def test_todo_lists_carry_their_items() -> None:
    todo = snapshot(FakeHomeAssistant())["todo.shopping"]
    assert "• Milch" in todo.text
    assert "✓ Batterien AA" in todo.text


def test_a_state_change_is_not_a_change() -> None:
    fake = FakeHomeAssistant()
    connector = make(fake)
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    fake.flip("light.kitchen_ceiling")
    assert [c for c in connector.changes(checkpoint.cursor) if not isinstance(c, Checkpoint)] == []


def test_links_open_in_the_companion_app_too() -> None:
    fake = FakeHomeAssistant()
    connector = make(fake)
    page = f"{fake.base_url}/config/entities?more-info-entity-id=light.kitchen_ceiling"
    assert connector.android_package == "io.homeassistant.companion.android"
    assert connector.app_url(page) == (
        "homeassistant://navigate/config/entities?more-info-entity-id=light.kitchen_ceiling"
    )
    assert connector.app_url("https://elsewhere.example/x") is None
