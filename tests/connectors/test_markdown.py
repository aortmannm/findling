"""Markdown folder connector: conformance plus titles and exclusions."""

from datetime import UTC, datetime

import pytest

from findling.connectors.markdown import MarkdownConfig, MarkdownConnector
from findling.sdk import Item
from findling.testing import ConnectorConformance
from tests.fakes.markdown import FakeNotesFolder


def make(fake: FakeNotesFolder) -> MarkdownConnector:
    config = MarkdownConfig(path=fake.root, link_template=fake.link_template)
    return MarkdownConnector(config)


class TestMarkdownConformance(ConnectorConformance):
    def make_fake(self) -> FakeNotesFolder:
        return FakeNotesFolder()

    def make_connector(self, fake: FakeNotesFolder) -> MarkdownConnector:
        return make(fake)

    def add_item(self, fake: FakeNotesFolder) -> str:
        return fake.write("Rezepte/Brot.md", "# Sauerteigbrot\n\n500 g Mehl")

    def change_item(self, fake: FakeNotesFolder, item_id: str) -> None:
        fake.write(item_id, "# Geändert\n\nNeuer Inhalt, deutlich länger als vorher.")

    def delete_item(self, fake: FakeNotesFolder, item_id: str) -> None:
        fake.remove(item_id)


def test_titles_front_matter_links_and_exclusions() -> None:
    fake = FakeNotesFolder()
    items = {e.id: e for e in make(fake).full_sync() if isinstance(e, Item)}
    assert set(items) == {"Runbooks/Backup.md", "Fahrrad.md"}
    backup = items["Runbooks/Backup.md"]
    assert backup.title == "Backup wiederherstellen"
    assert backup.tags == ["Runbooks"]
    assert backup.url == "http://git.example/me/notes/src/branch/main/Runbooks/Backup.md"
    bike = items["Fahrrad.md"]
    assert (bike.title, bike.text) == ("Fahrrad", "Federgabel: 80 psi.")
    assert bike.date == datetime(2024, 5, 1, tzinfo=UTC), "from the front matter"
    assert backup.date is None


def test_original_stays_inside_the_folder() -> None:
    fake = FakeNotesFolder()
    connector = make(fake)
    assert connector.original("Fahrrad.md", {}).data.endswith(b"80 psi.")
    with pytest.raises(ValueError, match="not a file"):
        connector.original("../../etc/passwd", {})
