"""The score each hit shows: 0..1, never missing, never rising down the list.

The index backend's own scores are a starting point only. Hits can come from
different queries (Meilisearch's first page is hybrid, later pages keyword-only),
and any re-ranking after the index changes the order. ``final_scores`` runs last,
on the list in the order it is shown, so the score always agrees with that order.
"""

from collections.abc import Sequence
from dataclasses import replace

from findling.index.base import SearchHit


def final_scores(
    hits: Sequence[SearchHit], *, ranked: bool = True, ceiling: float = 1.0
) -> list[SearchHit]:
    """The hits, each with a score in 0..1.

    ``ranked``: the list is in relevance order, so a score is capped at the one
    before it (a hit never shows more than one ranked above it). Pass False for a
    list in another order (newest first); its scores are only clamped to 0..1.
    ``ceiling``: the cap for the first hit, e.g. the last score of the page before.
    A hit without a score gets the cap (ranked) or 0 (not ranked).
    """
    cap = _clamp(ceiling)
    out: list[SearchHit] = []
    for hit in hits:
        if ranked:
            score = cap if hit.score is None else min(_clamp(hit.score), cap)
            cap = score
        else:
            score = 0.0 if hit.score is None else _clamp(hit.score)
        out.append(hit if hit.score == score else replace(hit, score=score))
    return out


def lowest_score(hits: Sequence[SearchHit]) -> float:
    """The cap for the page after ``hits`` (1.0 for no hits)."""
    scores = [_clamp(h.score) for h in hits if h.score is not None]
    return min(scores, default=1.0)


def _clamp(score: float) -> float:
    if score != score:  # NaN
        return 0.0
    return max(0.0, min(1.0, float(score)))
