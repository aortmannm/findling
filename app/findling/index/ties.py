"""Equal scores, ordered on purpose.

A keyword search often gives many hits exactly the same score: every mail from a
sender with its name in the subject ties with the one archived document from it. The
index then orders them by its internal document id, so the document lands anywhere
among the mails. ``spread_ties`` orders each run of equal scores by source instead: the
sources with the fewest hits in the run come first. A flood from one source then can't
bury the single hit of another.
"""

from collections.abc import Sequence
from dataclasses import replace

from findling.index.base import SearchHit

#: The most a score is lowered to show the order within a run of equal scores.
STEP = 1e-6


def spread_ties(hits: Sequence[SearchHit]) -> list[SearchHit]:
    """``hits`` (best first) with each run of equal scores ordered by how many of the
    run's hits each source has, fewest first.

    Scores step down by a tiny amount from one group to the next, so they still agree
    with the order. Hits whose order is still arbitrary (sources with as many hits in
    the run, or hits of one source) keep equal scores.
    """
    out: list[SearchHit] = []
    start = 0
    while start < len(hits):
        score = hits[start].score
        end = start + 1
        while end < len(hits) and score is not None and hits[end].score == score:
            end += 1
        run = hits[start:end]
        if score is None or len({h.source for h in run}) < 2:
            out += run
        else:
            following = hits[end].score if end < len(hits) else None
            out += _fewest_first(run, score, following)
        start = end
    return out


def _fewest_first(
    run: Sequence[SearchHit], score: float, following: float | None
) -> list[SearchHit]:
    count: dict[str, int] = {}
    for hit in run:
        count[hit.source] = count.get(hit.source, 0) + 1
    levels = sorted(set(count.values()))
    if len(levels) == 1:
        return list(run)
    # Never step down to (or below) the next run's score.
    step = STEP if following is None else min(STEP, (score - following) / (len(levels) + 1))
    ordered = sorted(run, key=lambda h: count[h.source])  # stable: keeps the index's order
    return [
        hit
        if count[hit.source] == levels[0]
        else replace(hit, score=score - step * levels.index(count[hit.source]))
        for hit in ordered
    ]
