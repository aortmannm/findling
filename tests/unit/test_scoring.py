"""The score each hit shows: 0..1, never missing, never rising down the list."""

from datetime import UTC, datetime

from findling.index.base import SearchHit
from findling.index.scoring import final_scores, lowest_score


def hit(score: float | None) -> SearchHit:
    return SearchHit("notes", "a", "note", "t", "", None, datetime(2026, 1, 1, tzinfo=UTC), score)


def scores(hits: list[SearchHit]) -> list[float | None]:
    return [h.score for h in hits]


def test_ranked_scores_are_in_range_and_never_rise() -> None:
    raw = [1.7, 0.9, 0.95, None, -0.2, 0.1, float("nan")]
    assert scores(final_scores([hit(s) for s in raw])) == [1.0, 0.9, 0.9, 0.9, 0.0, 0.0, 0.0]


def test_a_later_page_stays_below_the_page_before() -> None:
    first = final_scores([hit(0.9), hit(0.4)])
    later = final_scores([hit(0.8), hit(0.3)], ceiling=lowest_score(first))
    assert scores(later) == [0.4, 0.3]


def test_unranked_lists_keep_their_scores_only_clamped() -> None:
    assert scores(final_scores([hit(0.2), hit(None), hit(3.0)], ranked=False)) == [0.2, 0.0, 1.0]


def test_hits_with_fitting_scores_are_left_alone() -> None:
    same = hit(0.5)
    assert final_scores([same])[0] is same
    assert lowest_score([]) == 1.0
