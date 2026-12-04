"""Homepage connector: conformance, service mapping, access problems, config folder."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from findling.connectors.homepage import HomepageConfig, HomepageConnector, HomepageError
from findling.sdk import Item
from findling.testing import ConnectorConformance
from tests.fakes.homepage import FakeHomepage


def make(fake: FakeHomepage, **settings: object) -> HomepageConnector:
    config = HomepageConfig.model_validate({"url": fake.base_url, **settings})
    return HomepageConnector(config, transport=fake.transport)


def items_of(connector: HomepageConnector) -> dict[str, Item]:
    return {e.id: e for e in connector.full_sync() if isinstance(e, Item)}


class TestHomepageConformance(ConnectorConformance):
    def make_fake(self) -> FakeHomepage:
        return FakeHomepage()

    def make_connector(self, fake: FakeHomepage) -> HomepageConnector:
        return make(fake)

    def add_item(self, fake: FakeHomepage) -> str:
        fake.services["Medien"] = [{"name": "Immich", "href": "http://immich.example:2283"}]
        return "service:Medien/Immich"

    def change_item(self, fake: FakeHomepage, item_id: str) -> None:
        name = item_id.rsplit("/", 1)[1]
        next(e for e in fake.entries() if e["name"] == name)["description"] = "geändert"

    def delete_item(self, fake: FakeHomepage, item_id: str) -> None:
        group, name = item_id.split(":", 1)[1].split("/", 1)
        table = fake.services if group in fake.services else fake.bookmarks
        table[group] = [e for e in table[group] if e["name"] != name]


def test_services_and_bookmarks_link_to_themselves() -> None:
    items = {i.title: i for i in items_of(make(FakeHomepage())).values()}
    assert set(items) == {"Paperless", "Nextcloud", "Home Assistant", "Zigbee", "Proxmox wiki"}
    paperless = items["Paperless"]
    assert paperless.url == "http://paperless.example:8000"
    assert paperless.kind == "service"
    assert paperless.tags == ["Dokumente"]
    assert paperless.text.splitlines() == [
        "Scans und Rechnungen",
        "Dokumente",
        "http://paperless.example:8000",
        "paperless.internal",
    ]
    assert items["Home Assistant"].text.splitlines()[-1] == "homeassistant.internal"
    assert items["Proxmox wiki"].kind == "bookmark"
    assert all(i.effective_date is None for i in items.values()), "no 1970 dates"


def test_nested_groups_are_part_of_the_id_and_tags() -> None:
    items = items_of(make(FakeHomepage()))
    zigbee = items["service:Smart Home/Licht/Zigbee"]
    assert zigbee.tags == ["Smart Home", "Licht"]
    assert "Smart Home / Licht" in zigbee.text.splitlines()


def test_widget_secrets_and_monitor_credentials_are_never_indexed() -> None:
    indexed = repr(list(items_of(make(FakeHomepage())).values()))
    for secret in ("widget-secret-1", "widget-secret-2", "geheim", "mon:"):
        assert secret not in indexed


def test_a_host_homepage_does_not_allow_gets_a_hint() -> None:
    fake = FakeHomepage()
    fake.allowed_hosts = {"homepage.internal:3000"}
    connector = make(fake)
    health = connector.health()
    assert not health.ok
    assert "HOMEPAGE_ALLOWED_HOSTS" in (health.detail or "")
    assert "homepage.example:3000" in (health.detail or "")
    with pytest.raises(HomepageError, match="HOMEPAGE_ALLOWED_HOSTS"):
        list(connector.full_sync())


def test_signs_in_at_a_proxy_with_basic_auth() -> None:
    fake = FakeHomepage()
    fake.basic_auth = ("leser", "lesen-123")
    assert not make(fake).health().ok
    connector = make(fake, username="leser", password="lesen-123")
    assert connector.health().ok
    assert "service:Dokumente/Paperless" in items_of(connector)


def test_sends_an_extra_header_for_a_proxy() -> None:
    fake = FakeHomepage()
    fake.required_header = ("X-Proxy-Key", "schluessel")
    connector = make(fake, header_name="X-Proxy-Key", header_value="schluessel")
    assert connector.health().ok


def test_a_refused_sign_in_is_explained() -> None:
    fake = FakeHomepage()
    fake.basic_auth = ("leser", "lesen-123")
    health = make(fake).health()
    assert "401" in (health.detail or "")
    assert "username" in (health.detail or "")


SERVICES_YAML = """\
- Dokumente:
    - Paperless:
        href: http://paperless.example:8000
        description: Scans und Rechnungen
        siteMonitor: http://paperless.internal:8000
        widget:
          type: paperlessngx
          key: widget-secret-1
- Smart Home:
    - Home Assistant:
        href: http://homeassistant.example:8123
        ping: homeassistant.internal
    - Licht:
        - Zigbee:
            href: http://zigbee.example:8080
            description: Lampen und Schalter
- Intern:
    - Ohne Link:
        description: not indexed
    - Platzhalter:
        href: "{{HOMEPAGE_VAR_URL}}"
"""

BOOKMARKS_YAML = """\
- Docs:
    - Proxmox wiki:
        - abbr: PX
          href: http://wiki.example/proxmox
"""


def from_folder(folder: Path) -> HomepageConnector:
    return HomepageConnector(HomepageConfig(config_dir=folder))


def test_reads_a_config_folder_like_the_api(tmp_path: Path) -> None:
    (tmp_path / "services.yaml").write_text(SERVICES_YAML)
    (tmp_path / "bookmarks.yaml").write_text(BOOKMARKS_YAML)
    connector = from_folder(tmp_path)
    assert connector.health().ok
    items = items_of(connector)
    assert set(items) == {
        "service:Dokumente/Paperless",
        "service:Smart Home/Home Assistant",
        "service:Smart Home/Licht/Zigbee",
        "bookmark:Docs/Proxmox wiki",
    }
    assert items["bookmark:Docs/Proxmox wiki"].url == "http://wiki.example/proxmox"
    assert "widget-secret-1" not in repr(items)


def test_a_folder_without_bookmarks_is_fine(tmp_path: Path) -> None:
    (tmp_path / "services.yaml").write_text(SERVICES_YAML)
    assert len(items_of(from_folder(tmp_path))) == 3


def test_a_folder_without_services_yaml_is_unhealthy(tmp_path: Path) -> None:
    health = from_folder(tmp_path).health()
    assert not health.ok
    assert "services.yaml" in (health.detail or "")


@pytest.mark.parametrize(
    "settings",
    [
        {},
        {"url": "http://homepage.example:3000", "config_dir": "/config"},
        {"url": "homepage.example:3000"},
        {"url": "http://homepage.example:3000", "password": "ohne-namen"},
        {"url": "http://homepage.example:3000", "header_name": "X-Proxy-Key"},
    ],
)
def test_config_needs_one_source_and_complete_credentials(settings: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        HomepageConfig.model_validate(settings)
