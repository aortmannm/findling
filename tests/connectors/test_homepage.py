"""Homepage connector: conformance plus service mapping."""

from findling.connectors.homepage import HomepageConfig, HomepageConnector
from findling.sdk import Item
from findling.testing import ConnectorConformance
from tests.fakes.homepage import FakeHomepage


def make(fake: FakeHomepage) -> HomepageConnector:
    return HomepageConnector(HomepageConfig(url=fake.base_url), transport=fake.transport)


class TestHomepageConformance(ConnectorConformance):
    def make_fake(self) -> FakeHomepage:
        return FakeHomepage()

    def make_connector(self, fake: FakeHomepage) -> HomepageConnector:
        return make(fake)

    def add_item(self, fake: FakeHomepage) -> str:
        fake.services["Medien"] = [{"name": "Immich", "href": "http://immich.example:2283"}]
        return "service:Medien/Immich"

    def change_item(self, fake: FakeHomepage, item_id: str) -> None:
        group, name = item_id.split(":", 1)[1].split("/", 1)
        entries = fake.services.get(group) or fake.bookmarks[group]
        next(e for e in entries if e["name"] == name)["description"] = "geändert"

    def delete_item(self, fake: FakeHomepage, item_id: str) -> None:
        group, name = item_id.split(":", 1)[1].split("/", 1)
        table = fake.services if group in fake.services else fake.bookmarks
        table[group] = [e for e in table[group] if e["name"] != name]


def test_services_and_bookmarks_link_to_themselves() -> None:
    items = {e.title: e for e in make(FakeHomepage()).full_sync() if isinstance(e, Item)}
    assert set(items) == {"Paperless", "Nextcloud", "Home Assistant", "Proxmox wiki"}
    assert items["Paperless"].url == "http://paperless.example:8000"
    assert items["Paperless"].text == "Scans und Rechnungen\nDokumente"
    assert items["Proxmox wiki"].kind == "bookmark"
    assert all(i.effective_date is None for i in items.values()), "no 1970 dates"
