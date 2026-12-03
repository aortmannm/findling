import json
from pathlib import Path
from typing import Any

import pytest

from findling.display import display_type, source_label

# Shared with the web app's copy of the table (web/src/lib/displayType.test.ts).
CASES: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent.parent / "display_types.json").read_text()
)


@pytest.mark.parametrize("case", CASES, ids=[c["why"] for c in CASES])
def test_display_type(case: dict[str, Any]) -> None:
    shown = display_type(case["kind"], case["title"], case["extra"])
    assert (shown.label, shown.file_type, shown.doc_type) == (
        case["label"],
        case["file_type"],
        case["doc_type"],
    )


@pytest.mark.parametrize(
    ("name", "type_name", "title", "label"),
    [
        ("homeassistant", "homeassistant", "Home Assistant", "Home Assistant"),
        ("paperless", "paperless", "", "Paperless"),
        ("paperless_work", "paperless", "", "Paperless work"),
        ("cloud", "nextcloud", "Nextcloud", "Cloud"),
    ],
)
def test_source_label(name: str, type_name: str, title: str, label: str) -> None:
    assert source_label(name, type_name, title) == label
