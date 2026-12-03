"""Nextcloud connector: the conformance suite plus WebDAV-specific behaviour."""

from findling.connectors.nextcloud import NextcloudConfig, NextcloudConnector
from findling.sdk import Checkpoint, Delete, Item
from findling.testing import ConnectorConformance
from tests.fakes.nextcloud import APP_PASSWORD, USER, FakeNextcloud


def make(fake: FakeNextcloud, **options: object) -> NextcloudConnector:
    settings = {"url": fake.base_url, "user": USER, "token": APP_PASSWORD, **options}
    return NextcloudConnector(NextcloudConfig.model_validate(settings), transport=fake.transport)


class TestNextcloudConformance(ConnectorConformance):
    def make_fake(self) -> FakeNextcloud:
        return FakeNextcloud()

    def make_connector(self, fake: FakeNextcloud) -> NextcloudConnector:
        return make(fake)

    def add_item(self, fake: FakeNextcloud) -> str:
        return str(fake.put("Documents/Einkaufsliste.txt", b"Milch, Brot"))

    def change_item(self, fake: FakeNextcloud, item_id: str) -> None:
        fake.put(fake.path_of(int(item_id)), b"Luftdruck 85 psi.")

    def delete_item(self, fake: FakeNextcloud, item_id: str) -> None:
        fake.remove(fake.path_of(int(item_id)))


def sync(connector: NextcloudConnector) -> tuple[dict[str, Item], str]:
    events = list(connector.full_sync())
    checkpoint = events[-1]
    assert isinstance(checkpoint, Checkpoint)
    return {e.id: e for e in events if isinstance(e, Item)}, checkpoint.cursor


def changes(connector: NextcloudConnector, cursor: str) -> list[Item | Delete]:
    return [c for c in connector.changes(cursor) if not isinstance(c, Checkpoint)]


def test_indexes_text_and_skips_photos() -> None:
    items, _ = sync(make(FakeNextcloud()))
    by_title = {i.title: i for i in items.values()}
    assert set(by_title) == {"Federgabel Einstellungen.md", "Packliste.txt", "backup.zip"}
    note = by_title["Federgabel Einstellungen.md"]
    assert note.text == "Luftdruck 80 psi, Rebound 6 Klicks."
    assert note.extra == {"path": "/Documents/Federgabel Einstellungen.md", "folder": "Documents"}
    assert by_title["Packliste.txt"].text == "Zelt, Kocher, Äpfel"
    assert by_title["backup.zip"].text == "", "unknown types are found by name only"


def test_no_change_costs_one_request() -> None:
    fake = FakeNextcloud()
    connector = make(fake)
    _, cursor = sync(connector)
    fake.propfinds.clear()
    assert changes(connector, cursor) == []
    assert fake.propfinds == [""]


def test_only_changed_folders_are_listed_again() -> None:
    fake = FakeNextcloud()
    connector = make(fake)
    _, cursor = sync(connector)
    fake.put("Documents/Reisen/Packliste.txt", b"Zelt, Kocher, Stirnlampe")
    fake.propfinds.clear()
    [change] = changes(connector, cursor)
    assert isinstance(change, Item)
    assert "Stirnlampe" in change.text
    assert sorted(fake.propfinds) == ["", "Documents", "Documents/Reisen"]


def test_a_move_keeps_the_id() -> None:
    fake = FakeNextcloud()
    connector = make(fake)
    items, cursor = sync(connector)
    [note_id] = [i.id for i in items.values() if i.title == "Packliste.txt"]
    fake.move("Documents/Reisen/Packliste.txt", "Archiv/Packliste.txt")
    [change] = changes(connector, cursor)
    assert isinstance(change, Item)
    assert change.id == note_id
    assert change.extra["path"] == "/Archiv/Packliste.txt"


def test_exclude_patterns_and_root() -> None:
    items, _ = sync(make(FakeNextcloud(), exclude=["Archiv/*"]))
    assert "backup.zip" not in {i.title for i in items.values()}
    items, _ = sync(make(FakeNextcloud(), root="Documents/Reisen"))
    assert {i.title for i in items.values()} == {"Packliste.txt"}


def test_large_files_are_not_downloaded() -> None:
    fake = FakeNextcloud()
    items, _ = sync(make(fake, max_file_mb=0.00001))
    assert all(i.text == "" for i in items.values())
    assert not [r for r in fake.requests if r.method == "GET"]


def test_health_names_bad_credentials() -> None:
    fake = FakeNextcloud()
    connector = make(fake, token="wrong")
    assert "app password" in connector.health().detail


def test_original_is_the_file_by_its_path() -> None:
    fake = FakeNextcloud()
    items, _ = sync(make(fake))
    note = next(i for i in items.values() if i.title == "Packliste.txt")
    original = make(fake).original(note.id, note.extra)
    assert original.data == "Zelt, Kocher, Äpfel".encode()
    assert original.filename == "Packliste.txt"
