"""The relevance eval's scoring: ranks, ties, metrics and paging like the web app."""

import pytest
from bench.eval_search import Key, Scored, rank_of, scroll, summarize, tie_rank

A, B, C, D = ("s", "a"), ("s", "b"), ("s", "c"), ("s", "d")


def test_rank_is_the_first_expected_hit() -> None:
    assert rank_of([A, B, C], {C, B}) == 2
    assert rank_of([A, B], {D}) is None


def test_tied_hits_share_the_average_rank() -> None:
    # B, C and D have the same score: B is first by chance, on average it is second.
    assert tie_rank([A, B, C, D], [0.9, 0.5, 0.5, 0.5], {B}) == 3.0
    # Two of three tied hits are expected: the first of them is on average at 4/3 within.
    assert tie_rank([A, B, C, D], [0.9, 0.5, 0.5, 0.5], {B, D}) == pytest.approx(1 + 4 / 3)
    assert tie_rank([A, B, C], [0.9, 0.8, 0.7], {B}) == 2.0
    assert tie_rank([A, B], [None, None], {B}) == 2.0
    assert tie_rank([A, B], [0.9, 0.8], {D}) is None


def test_metrics() -> None:
    m = summarize([1, 4, None, 12])
    assert m["mrr"] == pytest.approx((1 + 1 / 4 + 1 / 12) / 4)
    assert (m["recall@1"], m["recall@5"], m["recall@10"]) == (0.25, 0.5, 0.5)


def test_scroll_asks_each_page_at_the_hits_shown_so_far() -> None:
    # A short first page (2 hits), then pages of the rest, as the web app pages.
    pages: dict[int, tuple[list[Scored], bool]] = {
        0: ([(A, 0.9), (B, 0.8)], True),
        2: ([(C, 0.5), (D, 0.5)], False),
    }
    asked: list[int] = []

    def page(text: str, offset: int) -> tuple[list[Scored], bool]:
        asked.append(offset)
        return pages[offset]

    hits, first = scroll(page, "q", depth=10)
    keys: list[Key] = [k for k, _ in hits]
    assert (keys, first, asked) == ([A, B, C, D], 2, [0, 2])
