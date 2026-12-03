from datetime import UTC, datetime

import pytest

from findling.sdk import Item

WHEN = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)


def item(**overrides: object) -> Item:
    fields: dict[str, object] = {
        "id": "1",
        "kind": "note",
        "title": "Packing list",
        "text": "Tent",
        "url": "http://notes.example/notes/1",
        "updated": WHEN,
    }
    return Item(**{**fields, **overrides})  # type: ignore[arg-type]


@pytest.mark.parametrize("url", ["/notes/1", "notes.example/notes/1", "ftp://notes.example/1"])
def test_deep_link_must_be_an_absolute_http_url(url: str) -> None:
    with pytest.raises(ValueError, match="url"):
        item(url=url)


def test_updated_must_carry_a_timezone() -> None:
    with pytest.raises(ValueError, match="timezone"):
        item(updated=datetime(2026, 3, 1, 12, 0))


def test_id_must_not_be_empty() -> None:
    with pytest.raises(ValueError, match="id"):
        item(id="")
