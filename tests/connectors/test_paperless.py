"""Paperless connector: the conformance suite plus Paperless-specific behaviour."""

from datetime import UTC, datetime

from findling.connectors.paperless import PaperlessConfig, PaperlessConnector
from findling.sdk import Checkpoint, Delete, Item
from findling.testing import ConnectorConformance
from tests.fakes.paperless import TOKEN, FakePaperless


def make(fake: FakePaperless, **options: object) -> PaperlessConnector:
    config = PaperlessConfig.model_validate({"url": fake.base_url, "token": TOKEN, **options})
    return PaperlessConnector(config, transport=fake.transport)


class TestPaperlessConformance(ConnectorConformance):
    reports_deletes = False  # Paperless has no list of deleted documents

    def make_fake(self) -> FakePaperless:
        return FakePaperless()

    def make_connector(self, fake: FakePaperless) -> PaperlessConnector:
        return make(fake)

    def add_item(self, fake: FakePaperless) -> str:
        return str(fake.add("Kaufvertrag Auto", "Kaufpreis 1.234 EUR"))

    def change_item(self, fake: FakePaperless, item_id: str) -> None:
        fake.edit(int(item_id), content="Federgabel und Dämpfer Service, 129,00 EUR.")

    def delete_item(self, fake: FakePaperless, item_id: str) -> None:
        fake.remove(int(item_id))


def items(connector: PaperlessConnector) -> dict[str, Item]:
    return {e.id: e for e in connector.full_sync() if isinstance(e, Item)}


def test_maps_ocr_text_tags_and_metadata() -> None:
    doc = items(make(FakePaperless()))["2"]
    assert doc.title == "Police Hausrat"
    assert doc.text == "Versicherungsschein Nr. 4711"
    assert doc.tags == ["Versicherung"]
    assert doc.extra == {
        "correspondent": "Muster Versicherung AG",
        "document_type": "Rechnung",
        "created": "2026-01-02",
    }
    assert doc.keywords == ["Muster Versicherung AG", "Rechnung"], "searchable, not only shown"
    assert doc.url == "http://paperless.example:8000/documents/2/details"
    assert doc.date == datetime(2026, 1, 2, tzinfo=UTC), "the document date, not 'modified'"


def test_reads_every_page() -> None:
    fake = FakePaperless(page_size=1)
    assert set(items(make(fake))) == {"1", "2", "3"}


def test_excluded_tags_are_not_indexed_and_leave_when_added() -> None:
    fake = FakePaperless()
    connector = make(fake, exclude_tags=["Versicherung"])
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    assert "2" not in items(connector)
    fake.edit(1, tags=[1, 2])
    changes = [c for c in connector.changes(checkpoint.cursor) if not isinstance(c, Checkpoint)]
    assert changes == [Delete("1")]


def test_webhook_fetches_the_document() -> None:
    fake = FakePaperless()
    connector = make(fake)
    [item] = connector.handle_webhook({"id": "3"})
    assert isinstance(item, Item)
    assert item.title == "Garantie Fahrradschloss"
    fake.remove(3)
    assert list(connector.handle_webhook({"id": "3"})) == [Delete("3")]


def test_health_names_a_bad_token() -> None:
    connector = PaperlessConnector(
        PaperlessConfig(url=FakePaperless.base_url, token="wrong"),
        transport=FakePaperless().transport,
    )
    health = connector.health()
    assert not health.ok
    assert "token" in health.detail


def test_original_is_the_downloadable_pdf() -> None:
    original = make(FakePaperless()).original("2", {})
    assert (original.mime, original.filename) == ("application/pdf", "document-2.pdf")
    assert original.data.startswith(b"%PDF")
