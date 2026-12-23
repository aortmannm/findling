"""The Meilisearch backend against a real server: `-m meili`, with FINDLING_TEST_MEILI_URL set.

    docker run -d -p 127.0.0.1:7701:7700 -e MEILI_MASTER_KEY=test-master-key-0123456789 \\
        getmeili/meilisearch:v1.60.1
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

from findling.index.base import IndexChunk, SearchFilters, SearchQuery
from findling.index.meilisearch import MeilisearchError, MeilisearchIndex, synonym_map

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


ALL = frozenset({"notes", "recipes", "mail"})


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
    hits = index.search(SearchQuery("Luftdruk", visible=ALL)).hits  # typo on purpose
    assert [(h.item_id, h.url) for h in hits] == [("1", "http://notes.example/notes/1")]
    assert "<mark>" in hits[0].snippet
    assert hits[0].extra == {"path": "/Bike/fork.pdf"}  # for the hit's type label


def test_vector_search_finds_by_meaning(index: MeilisearchIndex) -> None:
    index.replace_item("notes", "1", [chunk("1", 0, "Federgabel", "Luftdruck", [1, 0, 0])])
    index.replace_item("notes", "2", [chunk("2", 0, "Packing list", "Tent", [0, 1, 0])])
    index.wait_for_tasks()
    hits = index.search(
        SearchQuery("fork settings", vector=[0.9, 0.1, 0], semantic_ratio=1.0, visible=ALL)
    ).hits
    assert hits[0].item_id == "1"


def test_replace_drops_old_chunks_and_empty_removes(index: MeilisearchIndex) -> None:
    index.replace_item(
        "notes", "1", [chunk("1", n, "Liste", f"Teil {n} Zelt", [1, 0, 0]) for n in range(3)]
    )
    index.replace_item("notes", "1", [chunk("1", 0, "Liste", "nur noch Kocher", [1, 0, 0])])
    index.wait_for_tasks()
    assert index.search(SearchQuery("Zelt", visible=ALL)).hits == []
    index.replace_item("notes", "1", [])
    index.wait_for_tasks()
    assert index.search(SearchQuery("Kocher", visible=ALL)).hits == []


def test_source_filter(index: MeilisearchIndex) -> None:
    index.replace_item("notes", "1", [chunk("1", 0, "Zelt", "Zelt", [1, 0, 0])])
    index.wait_for_tasks()
    assert (
        index.search(
            SearchQuery("Zelt", filters=SearchFilters(sources=["recipes"]), visible=ALL)
        ).hits
        == []
    )
    assert (
        len(
            index.search(
                SearchQuery("Zelt", filters=SearchFilters(sources=["notes"]), visible=ALL)
            ).hits
        )
        == 1
    )


def test_sources_outside_visible_are_never_found(index: MeilisearchIndex) -> None:
    index.replace_item("notes", "1", [chunk("1", 0, "Zelt", "Zelt", [1, 0, 0])])
    index.wait_for_tasks()
    hidden = frozenset({"recipes"})
    by_meaning = SearchQuery("tent", vector=[1, 0, 0], semantic_ratio=1.0, visible=hidden)
    assert index.search(by_meaning).hits == []
    keyword = index.search(
        SearchQuery("Zelt", filters=SearchFilters(sources=["notes"]), visible=hidden)
    )
    assert keyword.hits == []
    assert not keyword.totals
    assert index.search(SearchQuery("Zelt", visible=frozenset())).hits == []


def test_synonyms_and_keywords_find_a_document_by_what_it_is(index: MeilisearchIndex) -> None:
    invoice = replace(
        chunk("1", 0, "Scan 0042", "Betrag 1.234 EUR", [1, 0, 0]),
        keywords=("Muster Möbel GmbH", "Rechnung"),
    )
    index.replace_item("notes", "1", [invoice])
    index.replace_item("notes", "2", [chunk("2", 0, "Packing list", "Tent", [0, 1, 0])])
    index.wait_for_tasks()
    for text in ("muster rechnung", "muster invoice", "muster quittung", "muster bill"):
        hits = index.search(SearchQuery(text, visible=ALL)).hits
        assert [h.item_id for h in hits] == ["1"], text


def test_synonym_groups_map_every_word_to_the_others() -> None:
    assert synonym_map([["Bill", "invoice"], ["invoice", "Rechnung"], ["solo"]]) == {
        "bill": ["invoice"],
        "invoice": ["bill", "rechnung"],
        "rechnung": ["invoice"],
    }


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
    query = SearchQuery("Zelt", vector=[1, 0, 0], semantic_ratio=0.5, limit=10, visible=ALL)
    everything = {h.item_id for h in index.search(query).hits}
    assert everything == {"kw", "close", "near", "far"}
    cut = index.search(
        SearchQuery(
            "Zelt", vector=[1, 0, 0], semantic_ratio=0.5, limit=10, min_similarity=0.8, visible=ALL
        )
    ).hits
    assert {h.item_id for h in cut} == {"kw", "close", "near"}
    assert next(h for h in cut if h.item_id == "kw").keyword_match
    capped = index.search(
        SearchQuery(
            "Zelt", vector=[1, 0, 0], semantic_ratio=0.5, limit=10, max_semantic=1, visible=ALL
        )
    ).hits
    assert {h.item_id for h in capped} == {"kw", "close"}


def test_pages_follow_each_other_and_totals_count_items(index: MeilisearchIndex) -> None:
    for n in range(25):
        chunks = [chunk(f"m{n}", c, f"Zelt {n}", f"Zelt Teil {c}", [0, 1, 0]) for c in range(2)]
        index.replace_item("mail", f"m{n}", [replace(c, source="mail") for c in chunks])
    for n in range(3):
        index.replace_item("notes", f"n{n}", [chunk(f"n{n}", 0, "Zelt", "Zelt", [0, 1, 0])])
    index.wait_for_tasks()
    first = index.search(SearchQuery("Zelt", limit=20, visible=ALL))
    second = index.search(SearchQuery("Zelt", limit=20, offset=20, visible=ALL))
    assert (len(first.hits), first.has_more) == (20, True)
    assert (len(second.hits), second.has_more) == (8, False)
    assert len({h.item_id for h in (*first.hits, *second.hits)}) == 28
    # Per item, not per chunk; on every page, not just the one that holds the hits.
    assert first.totals == second.totals == {"mail": 25, "notes": 3}
    assert not first.totals_are_lower_bounds
    filtered = index.search(
        SearchQuery("Zelt", limit=20, filters=SearchFilters(sources=["notes"]), visible=ALL)
    )
    assert filtered.totals == {"notes": 3}


def test_totals_count_meaning_only_hits_once_seen(index: MeilisearchIndex) -> None:
    index.replace_item("notes", "kw", [chunk("kw", 0, "Zelt", "Zelt", [0, 1, 0])])
    index.replace_item("notes", "close", [chunk("close", 0, "Tent", "camping", [1, 0, 0])])
    index.replace_item("notes", "far", [chunk("far", 0, "Tax", "receipts", [0, 0, 1])])
    index.wait_for_tasks()
    found = index.search(
        SearchQuery(
            "Zelt", vector=[1, 0, 0], limit=10, min_similarity=0.8, max_semantic=3, visible=ALL
        )
    )
    assert {h.item_id for h in found.hits} == {"kw", "close"}
    assert found.totals == {"notes": 2}
    assert not found.totals_are_lower_bounds  # the whole list was looked at


def test_paging_reaches_every_keyword_match_and_ends(index: MeilisearchIndex) -> None:
    # Many close meanings without the word push the keyword matches out of the
    # hybrid ranking; paging must still reach each match once, then stop.
    for n in range(60):
        index.replace_item(
            "notes", f"s{n}", [chunk(f"s{n}", 0, "Tent", "camping", [1, 0.01 * n, 0])]
        )
    for n in range(25):
        index.replace_item("notes", f"k{n}", [chunk(f"k{n}", 0, f"Zelt {n}", "Zelt", [0, 0, 1])])
    index.wait_for_tasks()
    seen: list[str] = []
    scores: list[float] = []
    offset, pages = 0, 0
    while True:
        found = index.search(
            SearchQuery(
                "Zelt", vector=[1, 0, 0], limit=10, offset=offset, min_similarity=0.9, visible=ALL
            )
        )
        pages += 1
        seen += [h.item_id for h in found.hits]
        scores += [h.score for h in found.hits if h.score is not None]
        offset += len(found.hits)
        if not found.has_more:
            break
        assert found.hits, "a page that promises more is never empty"
        assert pages < 10
    keyword = {i for i in seen if i.startswith("k")}
    assert keyword == {f"k{n}" for n in range(25)}
    assert len(seen) == len(set(seen))
    assert found.totals == {"notes": len(seen)}
    # Later pages come from a keyword-only query; their scores still never rise.
    assert len(scores) == len(seen)
    assert all(0 <= s <= 1 for s in scores)
    assert scores == sorted(scores, reverse=True)
    assert not found.totals_are_lower_bounds


def test_scores_never_rise_from_one_page_to_the_next(index: MeilisearchIndex) -> None:
    # Mostly by meaning, the hybrid first page scores its keyword hit low (0.5); the
    # next pages are keyword-only, where the same kind of hit scores 1.
    index.replace_item("notes", "near", [chunk("near", 0, "Tent", "camping", [1, 0.6, 0])])
    for n in range(4):
        index.replace_item("notes", f"k{n}", [chunk(f"k{n}", 0, "Zelt", "Zelt", [0, 0, 1])])
    index.wait_for_tasks()
    scores: list[float] = []
    for offset in (0, 2, 4):
        found = index.search(
            SearchQuery(
                "Zelt",
                vector=[1, 0, 0],
                semantic_ratio=0.9,
                limit=2,
                offset=offset,
                min_similarity=0.5,
                visible=ALL,
            )
        )
        scores += [h.score for h in found.hits if h.score is not None]
    assert len(scores) == 5
    assert scores == sorted(scores, reverse=True), scores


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
    dates = {h.item_id: h.date for h in index.search(SearchQuery("Zelt", visible=ALL)).hits}
    assert dates == {"old": happened, "new": WHEN, "none": None}
    found = index._call(
        "POST",
        f"/indexes/{index.config.index_name}/search",
        json={"q": "", "filter": f"date < {int(WHEN.timestamp())}", "sort": ["date:asc"]},
    )
    assert [h["item_id"] for h in found["hits"]] == ["old"]


def test_date_range_filter_and_undated_items(index: MeilisearchIndex) -> None:
    dates = {
        "jan": datetime(2026, 1, 15, tzinfo=UTC),
        "mar": datetime(2026, 3, 15, tzinfo=UTC),
        "undated": None,
    }
    for item_id, when in dates.items():
        index.replace_item(
            "notes", item_id, [replace(chunk(item_id, 0, "Zelt", "Zelt", [1, 0, 0]), date=when)]
        )
    index.wait_for_tasks()

    def found(
        filters: SearchFilters, text: str = "Zelt", *, newest_first: bool = False
    ) -> list[str]:
        query = SearchQuery(text, limit=10, filters=filters, newest_first=newest_first, visible=ALL)
        return [h.item_id for h in index.search(query).hits]

    february_on = SearchFilters(date_from=datetime(2026, 2, 1, tzinfo=UTC))
    assert found(february_on) == ["mar"]
    assert sorted(found(replace(february_on, include_undated=True))) == ["mar", "undated"]
    until_february = SearchFilters(date_to=datetime(2026, 2, 1, tzinfo=UTC), sources=["notes"])
    assert found(until_february) == ["jan"]
    assert sorted(found(SearchFilters())) == ["jan", "mar", "undated"]
    everything = SearchFilters(date_from=datetime(2000, 1, 1, tzinfo=UTC))
    assert found(everything, "", newest_first=True) == ["mar", "jan"]


def test_only_the_chosen_items_and_all_of_them_without_a_query(index: MeilisearchIndex) -> None:
    names = [f"dir/{n}" for n in range(8)]
    for n, item_id in enumerate(names):
        when = datetime(2026, 1, 1 + n, tzinfo=UTC)
        index.replace_item(
            "notes", item_id, [replace(chunk(item_id, 0, "Zelt", "Zelt", [1, 0, 0]), date=when)]
        )
    index.wait_for_tasks()
    chosen = SearchFilters(items={("notes", i) for i in names[:6]} | {("notes", "gone")})
    # The search box's limits on hits found only by meaning don't apply to a listing.
    listing = SearchQuery(
        "", limit=4, filters=chosen, newest_first=True, max_semantic=3, visible=ALL
    )
    first = index.search(listing)
    assert [h.item_id for h in first.hits] == ["dir/5", "dir/4", "dir/3", "dir/2"]
    assert (first.totals, first.has_more) == ({"notes": 6}, True)
    second = index.search(replace(listing, offset=4))
    assert [h.item_id for h in second.hits] == ["dir/1", "dir/0"]
    assert not second.has_more
    by_meaning = SearchQuery("tent", vector=[1, 0, 0], filters=chosen, visible=ALL)
    assert {h.item_id for h in index.search(by_meaning).hits} == set(names[:6])
    nothing = replace(listing, filters=SearchFilters(items=frozenset()))
    assert index.search(nothing).hits == []
