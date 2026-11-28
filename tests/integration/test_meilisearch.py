"""The Meilisearch backend against a real server: `-m meili`, with RECALLO_TEST_MEILI_URL set.

    docker run -d -p 127.0.0.1:7701:7700 -e MEILI_MASTER_KEY=test-master-key-0123456789 \\
        getmeili/meilisearch:v1.58.0
    export RECALLO_TEST_MEILI_URL=http://127.0.0.1:7701
    export RECALLO_TEST_MEILI_KEY=test-master-key-0123456789
    uv run pytest -m meili
"""

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest

from recallo.index.base import IndexChunk, SearchQuery
from recallo.index.meilisearch import MeilisearchError, MeilisearchIndex

pytestmark = pytest.mark.meili

WHEN = datetime(2026, 2, 1, tzinfo=UTC)


@pytest.fixture
def index() -> Iterator[MeilisearchIndex]:
    url = os.environ.get("RECALLO_TEST_MEILI_URL")
    if not url:
        pytest.skip("RECALLO_TEST_MEILI_URL is not set")
    config = MeilisearchIndex.Config(
        url=url,
        api_key=os.environ.get("RECALLO_TEST_MEILI_KEY"),
        index_name=f"test-{uuid.uuid4().hex[:8]}",
    )
    index = MeilisearchIndex(config)
    index.setup(3)
    yield index
    index._call("DELETE", f"/indexes/{config.index_name}")
    index.close()


def chunk(item_id: str, no: int, title: str, text: str, vector: list[float]) -> IndexChunk:
    return IndexChunk(
        source="notes",
        item_id=item_id,
        chunk_no=no,
        kind="note",
        title=title,
        text=text,
        url=f"http://notes.example/notes/{item_id}",
        updated=WHEN,
        vector=vector,
    )


def test_keyword_search_groups_chunks_per_item(index: MeilisearchIndex) -> None:
    index.replace_item(
        "notes",
        "1",
        [
            chunk("1", 0, "Federgabel", "Luftdruck 80 psi", [1, 0, 0]),
            chunk("1", 1, "Federgabel", "Rebound und Luftdruck", [1, 0, 0]),
        ],
    )
    index.replace_item("notes", "2", [chunk("2", 0, "Packing list", "Tent", [0, 1, 0])])
    index.wait_for_tasks()
    hits = index.search(SearchQuery("Luftdruk"))  # typo on purpose
    assert [(h.item_id, h.url) for h in hits] == [("1", "http://notes.example/notes/1")]
    assert "<mark>" in hits[0].snippet


def test_vector_search_finds_by_meaning(index: MeilisearchIndex) -> None:
    index.replace_item("notes", "1", [chunk("1", 0, "Federgabel", "Luftdruck", [1, 0, 0])])
    index.replace_item("notes", "2", [chunk("2", 0, "Packing list", "Tent", [0, 1, 0])])
    index.wait_for_tasks()
    hits = index.search(SearchQuery("fork settings", vector=[0.9, 0.1, 0], semantic_ratio=1.0))
    assert hits[0].item_id == "1"


def test_replace_drops_old_chunks_and_empty_removes(index: MeilisearchIndex) -> None:
    index.replace_item(
        "notes", "1", [chunk("1", n, "Liste", f"Teil {n} Zelt", [1, 0, 0]) for n in range(3)]
    )
    index.replace_item("notes", "1", [chunk("1", 0, "Liste", "nur noch Kocher", [1, 0, 0])])
    index.wait_for_tasks()
    assert index.search(SearchQuery("Zelt")) == []
    index.replace_item("notes", "1", [])
    index.wait_for_tasks()
    assert index.search(SearchQuery("Kocher")) == []


def test_source_filter(index: MeilisearchIndex) -> None:
    index.replace_item("notes", "1", [chunk("1", 0, "Zelt", "Zelt", [1, 0, 0])])
    index.wait_for_tasks()
    assert index.search(SearchQuery("Zelt", sources=["recipes"])) == []
    assert len(index.search(SearchQuery("Zelt", sources=["notes"]))) == 1


def test_a_different_vector_size_needs_a_reindex(index: MeilisearchIndex) -> None:
    with pytest.raises(MeilisearchError, match="--reindex"):
        index.setup(5)
    index.setup(5, reset=True)
    assert index.health().ok
