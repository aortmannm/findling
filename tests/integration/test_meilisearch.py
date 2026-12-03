"""The Meilisearch backend against a real server: `-m meili`, with FINDLING_TEST_MEILI_URL set.

    docker run -d -p 127.0.0.1:7701:7700 -e MEILI_MASTER_KEY=test-master-key-0123456789 \\
        getmeili/meilisearch:v1.58.0
    export FINDLING_TEST_MEILI_URL=http://127.0.0.1:7701
    export FINDLING_TEST_MEILI_KEY=test-master-key-0123456789
    uv run pytest -m meili
"""

import os
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from findling.index.base import IndexChunk, SearchQuery
from findling.index.meilisearch import MeilisearchError, MeilisearchIndex

pytestmark = pytest.mark.meili

WHEN = datetime(2026, 2, 1, tzinfo=UTC)


@pytest.fixture
def index() -> Iterator[MeilisearchIndex]:
    url = os.environ.get("FINDLING_TEST_MEILI_URL")
    if not url:
        pytest.skip("FINDLING_TEST_MEILI_URL is not set")
    config = MeilisearchIndex.Config(
        url=url,
        api_key=os.environ.get("FINDLING_TEST_MEILI_KEY"),
        index_name=f"test-{uuid.uuid4().hex[:8]}",
    )
    index = MeilisearchIndex(config)
    index.setup(3)
    yield index
    index._call("DELETE", f"/indexes/{config.index_name}")
    index.close()


def chunk(
    item_id: str, no: int, title: str, text: str, vector: list[float], **extra: str
) -> IndexChunk:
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
        extra=extra,
        date=WHEN,
    )


def test_keyword_search_groups_chunks_per_item(index: MeilisearchIndex) -> None:
    index.replace_item(
        "notes",
        "1",
        [
            chunk("1", 0, "Federgabel", "Luftdruck 80 psi", [1, 0, 0], path="/Bike/fork.pdf"),
            chunk("1", 1, "Federgabel", "Rebound und Luftdruck", [1, 0, 0]),
        ],
    )
    index.replace_item("notes", "2", [chunk("2", 0, "Packing list", "Tent", [0, 1, 0])])
    index.wait_for_tasks()
    hits = index.search(SearchQuery("Luftdruk"))  # typo on purpose
    assert [(h.item_id, h.url) for h in hits] == [("1", "http://notes.example/notes/1")]
    assert "<mark>" in hits[0].snippet
    assert hits[0].extra == {"path": "/Bike/fork.pdf"}  # for the hit's type label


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


def test_weak_meaning_only_hits_are_cut_but_keyword_hits_stay(index: MeilisearchIndex) -> None:
    index.replace_item("notes", "kw", [chunk("kw", 0, "Zelt", "Zelt und Kocher", [0, 0, 1])])
    index.replace_item("notes", "close", [chunk("close", 0, "Tent", "camping gear", [1, 0, 0])])
    index.replace_item("notes", "near", [chunk("near", 0, "Stove", "cooking", [0.9, 0.3, 0])])
    index.replace_item("notes", "far", [chunk("far", 0, "Tax", "receipts", [0, 1, 0])])
    index.wait_for_tasks()
    query = SearchQuery("Zelt", vector=[1, 0, 0], semantic_ratio=0.5, limit=10)
    everything = {h.item_id for h in index.search(query)}
    assert everything == {"kw", "close", "near", "far"}
    cut = index.search(
        SearchQuery("Zelt", vector=[1, 0, 0], semantic_ratio=0.5, limit=10, min_similarity=0.8)
    )
    assert {h.item_id for h in cut} == {"kw", "close", "near"}
    assert next(h for h in cut if h.item_id == "kw").keyword_match
    capped = index.search(
        SearchQuery("Zelt", vector=[1, 0, 0], semantic_ratio=0.5, limit=10, max_semantic=1)
    )
    assert {h.item_id for h in capped} == {"kw", "close"}


def test_the_date_comes_back_and_can_be_filtered_and_sorted(index: MeilisearchIndex) -> None:
    happened = datetime(2024, 5, 1, tzinfo=UTC)
    index.replace_item(
        "notes", "old", [replace(chunk("old", 0, "Zelt", "Zelt", [1, 0, 0]), date=happened)]
    )
    index.replace_item("notes", "new", [chunk("new", 0, "Zelt", "Zelt", [1, 0, 0])])
    index.replace_item(
        "notes", "none", [replace(chunk("none", 0, "Zelt", "Zelt", [1, 0, 0]), date=None)]
    )
    index.wait_for_tasks()
    dates = {h.item_id: h.date for h in index.search(SearchQuery("Zelt"))}
    assert dates == {"old": happened, "new": WHEN, "none": None}
    found = index._call(
        "POST",
        f"/indexes/{index.config.index_name}/search",
        json={"q": "", "filter": f"date < {int(WHEN.timestamp())}", "sort": ["date:asc"]},
    )
    assert [h["item_id"] for h in found["hits"]] == ["old"]
