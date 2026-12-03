"""Immich connector: conformance plus album and people mapping."""

from datetime import UTC, datetime

from findling.connectors.immich import ImmichConfig, ImmichConnector
from findling.sdk import Item
from findling.testing import ConnectorConformance
from tests.fakes.immich import API_KEY, FakeImmich


def make(fake: FakeImmich) -> ImmichConnector:
    config = ImmichConfig.model_validate({"url": fake.base_url, "token": API_KEY})
    return ImmichConnector(config, transport=fake.transport)


class TestImmichConformance(ConnectorConformance):
    def make_fake(self) -> FakeImmich:
        return FakeImmich()

    def make_connector(self, fake: FakeImmich) -> ImmichConnector:
        return make(fake)

    def add_item(self, fake: FakeImmich) -> str:
        return "album:" + fake.add_album("Hochzeit Anna", "Standesamt und Feier")

    def change_item(self, fake: FakeImmich, item_id: str) -> None:
        table = fake.albums if item_id.startswith("album:") else fake.people
        key = "albumName" if item_id.startswith("album:") else "name"
        table[item_id.split(":", 1)[1]][key] = "Umbenannt"

    def delete_item(self, fake: FakeImmich, item_id: str) -> None:
        table = fake.albums if item_id.startswith("album:") else fake.people
        del table[item_id.split(":", 1)[1]]


def test_albums_including_shared_and_only_named_people() -> None:
    items = [e for e in make(FakeImmich()).full_sync() if isinstance(e, Item)]
    assert sorted(i.title for i in items) == ["Erika Musterfrau", "Garten", "Norwegen 2025"]
    trip = next(i for i in items if i.title == "Norwegen 2025")
    assert "Trolltunga" in trip.text
    assert "2025-06-01 to 2025-06-14" in trip.text
    assert trip.extra == {"photos": 412}
    assert trip.date == datetime(2025, 6, 1, 8, tzinfo=UTC), "the first photo's day"
    person = next(i for i in items if i.kind == "person")
    assert person.date is None


def test_a_key_with_only_album_and_person_read_is_enough() -> None:
    assert make(FakeImmich()).health().ok


def test_a_key_missing_a_permission_is_explained() -> None:
    health = make(FakeImmich(scopes=frozenset({"album.read"}))).health()
    assert not health.ok
    assert "album.read and person.read" in health.detail


def test_suggests_immichs_own_external_domain() -> None:
    assert make(FakeImmich()).public_url_hint() == "https://photos.example.com"
