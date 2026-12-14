from datetime import UTC, datetime

from findling.index.base import SearchHit
from findling.index.ties import spread_ties


def hit(source: str, item_id: str, score: float | None) -> SearchHit:
    return SearchHit(
        source=source,
        item_id=item_id,
        kind="x",
        title=item_id,
        snippet="",
        url=None,
        updated=datetime(2026, 1, 1, tzinfo=UTC),
        score=score,
    )


def order(hits: list[SearchHit]) -> list[str]:
    return [h.item_id for h in hits]


def test_a_single_hit_of_a_source_comes_before_a_flood_from_another() -> None:
    hits = [hit("mail", f"m{n}", 0.9) for n in range(5)] + [hit("archive", "doc", 0.9)]
    hits.append(hit("mail", "weaker", 0.5))
    spread = spread_ties(hits)
    assert order(spread) == ["doc", "m0", "m1", "m2", "m3", "m4", "weaker"]
    scores = [h.score for h in spread if h.score is not None]
    assert scores[0] == 0.9
    assert len(set(scores[1:6])) == 1, "the mails' order among themselves is still open"
    assert 0.5 < scores[1] < 0.9, "scores agree with the order, above the next score"
    assert scores == sorted(scores, reverse=True)


def test_sources_with_as_many_hits_stay_tied_and_in_index_order() -> None:
    hits = [hit("a", "a1", 0.8), hit("b", "b1", 0.8), hit("a", "a2", 0.8), hit("b", "b2", 0.8)]
    assert spread_ties(hits) == hits


def test_different_scores_and_missing_scores_keep_their_order() -> None:
    hits = [hit("mail", "m1", 0.9), hit("archive", "d", 0.8), hit("mail", "m2", None)]
    assert spread_ties(hits) == hits
    assert spread_ties([]) == []
