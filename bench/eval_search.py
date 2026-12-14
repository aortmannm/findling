"""Search relevance: MRR, Recall@5 and Recall@10 of labelled queries, and each one's rank.

    # The invented corpus (bench/eval_corpus.py) in a throwaway Meilisearch index,
    # searched with the same code and settings as /api/v1/search. Reproducible.
    FINDLING_TEST_MEILI_URL=http://127.0.0.1:7701 uv run python -m bench.eval_search --corpus

    # A running Findling server (token with the ``search`` scope) and a labelled
    # dataset of its own content. Both are private: keep the dataset in data/.
    FINDLING_URL=http://127.0.0.1:8080 FINDLING_TOKEN_FILE=~/.config/findling-token \\
        uv run python -m bench.eval_search --dataset data/eval/live.json

``--json out.json`` writes the run; ``--compare baseline.json`` prints each query's rank
next to the baseline's. A dataset is a JSON list of
``{"query": "...", "expected": [{"source": "...", "id": "..."}], "note": "..."}``;
a query counts as found at the rank of the first hit that is any of its expected items.

Ranks are positions in the list as the web app shows it while scrolling: page after page
(``--limit`` hits each), each asked for at the offset of the hits shown so far, up to
``--depth`` hits. ``p1`` is the number of hits on the first page: it can be short, when
hits found only by meaning were cut from it. ``seen`` is the observed rank; ``rank`` (and
every metric) counts hits of equal score as tied (see ``tie_rank``), so runs compare
across reindexes.
"""

import argparse
import json
import os
import sys
import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

Key = tuple[str, str]  # (source, item id)
Scored = tuple[Key, float | None]
#: One page: (query, offset) -> its hits with their ranking scores, and whether more follow.
Page = Callable[[str, int], tuple[list[Scored], bool]]


@dataclass(frozen=True)
class Labelled:
    query: str
    expected: frozenset[Key]
    note: str = ""


def rank_of(hits: Sequence[Key], expected: Iterable[Key]) -> int | None:
    """The 1-based position of the first expected item in ``hits``, None if absent."""
    wanted = set(expected)
    return next((i for i, hit in enumerate(hits, 1) if hit in wanted), None)


def tie_rank(
    hits: Sequence[Key], scores: Sequence[float | None], expected: Iterable[Key]
) -> float | None:
    """The rank the first expected item gets on average when hits of equal score come in
    random order. Meilisearch orders ties by internal document id, which depends on the
    order of indexing, so the observed rank of a tied item changes between reindexes;
    this one doesn't. ``k`` expected items among ``n`` tied ones: the first of them is on
    average at ``(n + 1) / (k + 1)`` within the group."""
    first = rank_of(hits, expected)
    if first is None:
        return None
    score = scores[first - 1]
    if score is None:
        return float(first)
    start = first
    while start > 1 and scores[start - 2] == score:
        start -= 1
    end = first
    while end < len(hits) and scores[end] == score:
        end += 1
    wanted = set(expected)
    group = hits[start - 1 : end]
    k = sum(h in wanted for h in group)
    return start - 1 + (len(group) + 1) / (k + 1)


def summarize(ranks: Sequence[float | None]) -> dict[str, float]:
    """MRR (a miss counts 0), Recall@1/3/5/10 (share of queries found within k)."""
    n = len(ranks)
    if n == 0:
        return {
            "queries": 0,
            "mrr": 0.0,
            "recall@1": 0.0,
            "recall@3": 0.0,
            "recall@5": 0.0,
            "recall@10": 0.0,
        }
    found = [r for r in ranks if r is not None]
    result: dict[str, float] = {"queries": n, "mrr": sum(1 / r for r in found) / n}
    for k in (1, 3, 5, 10):
        result[f"recall@{k}"] = sum(r <= k for r in found) / n
    return result


def scroll(page: Page, text: str, *, depth: int) -> tuple[list[Scored], int]:
    """Pages of ``text`` until ``depth`` hits or the end; returns the hits and how many
    the first page held. Offsets follow ``web/src/lib/paging.ts``: the hits shown so far."""
    hits: list[Scored] = []
    seen: set[Key] = set()
    first: int | None = None
    more = True
    while more and len(hits) < depth:
        page_hits, more = page(text, len(hits))
        if first is None:
            first = len(page_hits)
        new = [h for h in page_hits if h[0] not in seen]
        if not new:
            break
        hits += new
        seen.update(h[0] for h in new)
    return hits[:depth], first or 0


def load_dataset(path: Path) -> list[Labelled]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [
        Labelled(
            query=row["query"],
            expected=frozenset((e["source"], str(e["id"])) for e in row["expected"]),
            note=row.get("note", ""),
        )
        for row in rows
    ]


# -- search backends -----------------------------------------------------------------------


def api_page(url: str, token: str, *, limit: int, ratio: float | None) -> Page:
    """One page of a running server's /api/v1/search."""

    client = httpx.Client(
        base_url=url.rstrip("/"), headers={"Authorization": f"Bearer {token}"}, timeout=30
    )

    def page(text: str, offset: int) -> tuple[list[Scored], bool]:
        params: dict[str, Any] = {"q": text, "limit": limit}
        if offset:
            params["offset"] = offset
        if ratio is not None:
            params["semantic_ratio"] = ratio
        response = client.get("/api/v1/search", params=params)
        response.raise_for_status()
        body = response.json()
        hits = [((h["source"], str(h["id"])), h.get("score")) for h in body["hits"]]
        return hits, bool(body.get("has_more"))

    return page


def corpus_page(
    *, limit: int, ratio: float | None
) -> tuple[Page, list[Labelled], Callable[[], None]]:
    """Indexes the invented corpus into a throwaway index; returns a page, cases, cleanup."""
    from bench.eval_corpus import CASES, DOCS
    from findling.config import SearchSettings
    from findling.embed.builtin import BuiltinEmbedder
    from findling.index.base import SearchQuery
    from findling.index.meilisearch import MeilisearchIndex
    from findling.ingest.pipeline import Pipeline
    from findling.sdk import Item
    from findling.state import StateStore

    name = f"eval-{uuid.uuid4().hex[:8]}"
    index = MeilisearchIndex(
        MeilisearchIndex.Config(
            url=os.environ.get("FINDLING_TEST_MEILI_URL", "http://127.0.0.1:7700"),
            api_key=os.environ.get("FINDLING_TEST_MEILI_KEY"),
            index_name=name,
        )
    )
    embedder = BuiltinEmbedder(
        BuiltinEmbedder.Config(cache_dir=Path.home() / ".cache" / "findling-test-models")
    )
    pipeline = Pipeline(index, embedder, StateStore(":memory:"))
    pipeline.prepare()
    for doc in DOCS:
        pipeline.upsert(
            doc.source,
            Item(
                id=doc.id,
                kind=doc.kind,
                title=doc.title,
                text=doc.text,
                url=f"http://{doc.source}.example/{doc.id}",
                updated=datetime(2026, 1, 1, tzinfo=UTC),
                tags=list(doc.tags),
                extra=dict(doc.extra),
                # What the Paperless connector puts in keywords.
                keywords=[
                    doc.extra[k] for k in ("correspondent", "document_type") if doc.extra.get(k)
                ],
            ),
        )
    pipeline.flush()
    settings = SearchSettings()
    sources = frozenset(d.source for d in DOCS)
    semantic = 0.5 if ratio is None else ratio  # the /api/v1/search default
    vectors: dict[str, list[float]] = {}

    def page(text: str, offset: int) -> tuple[list[Scored], bool]:
        vector = None
        if semantic > 0:
            if text not in vectors:
                vectors[text] = list(embedder.embed_query(text))
            vector = vectors[text]
        query = SearchQuery(
            text=text,
            vector=vector,
            limit=limit,
            offset=offset,
            semantic_ratio=semantic,
            min_similarity=settings.min_similarity,
            max_semantic=settings.max_semantic,
            visible=sources,
        )
        result = index.search(query)
        return [((h.source, h.item_id), h.score) for h in result.hits], result.has_more

    cases = [Labelled(c.query, frozenset(c.expected), c.note) for c in CASES]
    return page, cases, lambda: index._call("DELETE", f"/indexes/{name}")


def index_page(name: str, *, limit: int, ratio: float | None) -> Page:
    """An existing Meilisearch index (e.g. a copy of a real one), searched with this
    checkout's code and settings, which are applied to it first. Every source is visible."""
    from findling.config import SearchSettings
    from findling.embed.builtin import BuiltinEmbedder
    from findling.index.base import SearchQuery
    from findling.index.meilisearch import MeilisearchIndex

    index = MeilisearchIndex(
        MeilisearchIndex.Config(
            url=os.environ.get("FINDLING_TEST_MEILI_URL", "http://127.0.0.1:7700"),
            api_key=os.environ.get("FINDLING_TEST_MEILI_KEY"),
            index_name=name,
            task_timeout=3600,
        )
    )
    embedder = BuiltinEmbedder(BuiltinEmbedder.Config())
    index.setup(embedder.dimensions)
    counted = index._call(
        "POST", f"/indexes/{name}/search", json={"q": "", "limit": 0, "facets": ["source"]}
    )
    sources = frozenset(counted["facetDistribution"]["source"])
    settings = SearchSettings()
    semantic = 0.5 if ratio is None else ratio
    vectors: dict[str, list[float]] = {}

    def page(text: str, offset: int) -> tuple[list[Scored], bool]:
        vector = None
        if semantic > 0:
            if text not in vectors:
                vectors[text] = list(embedder.embed_query(text))
            vector = vectors[text]
        query = SearchQuery(
            text=text,
            vector=vector,
            limit=limit,
            offset=offset,
            semantic_ratio=semantic,
            min_similarity=settings.min_similarity,
            max_semantic=settings.max_semantic,
            visible=sources,
        )
        result = index.search(query)
        return [((h.source, h.item_id), h.score) for h in result.hits], result.has_more

    return page


# -- report --------------------------------------------------------------------------------


def run(cases: Sequence[Labelled], page: Page, *, depth: int) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for case in cases:
        started = time.perf_counter()
        scored, first = scroll(page, case.query, depth=depth)
        hits = [key for key, _ in scored]
        rank = tie_rank(hits, [score for _, score in scored], case.expected)
        rows.append(
            {
                "query": case.query,
                "note": case.note,
                "rank": None if rank is None else round(rank, 1),
                "seen": rank_of(hits, case.expected),
                "p1": first,
                "top": [f"{s}:{i}" for s, i in hits[:3]],
                "ms": round((time.perf_counter() - started) * 1000, 1),
            }
        )
    return {"metrics": summarize([r["rank"] for r in rows]), "queries": rows}


def _metrics_line(m: dict[str, float]) -> str:
    return (
        f"MRR {m['mrr']:.3f}  R@1 {m['recall@1']:.3f}  R@3 {m['recall@3']:.3f}  "
        f"R@5 {m['recall@5']:.3f}  R@10 {m['recall@10']:.3f}"
    )


def print_report(
    result: dict[str, Any], baseline: dict[str, Any] | None, *, show_top: bool
) -> None:
    before = {r["query"]: r["rank"] for r in baseline["queries"]} if baseline else {}
    print(
        f"{'rank':>5} {'was':>5} {'seen':>4} {'p1':>3}  query"
        if baseline
        else f"{'rank':>5} {'seen':>4} {'p1':>3}  query"
    )

    def fmt(rank: float | None) -> str:
        return "-" if rank is None else f"{rank:g}"

    for r in result["queries"]:
        line = f"{fmt(r['rank']):>5}"
        if baseline:
            line += f" {fmt(before[r['query']]) if r['query'] in before else '?':>5}"
        line += f" {fmt(r['seen']):>4} {r['p1']:>3}  {r['query']}"
        if r["note"]:
            line += f"  ({r['note']})"
        if show_top and r["rank"] != 1:
            line += f"  top: {', '.join(r['top'])}"
        print(line)
    print(f"\n{int(result['metrics']['queries'])} queries  {_metrics_line(result['metrics'])}")
    if baseline:
        print(f"baseline    {_metrics_line(baseline['metrics'])}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--corpus", action="store_true", help="the invented corpus in a throwaway index"
    )
    parser.add_argument(
        "--index",
        help="search this existing index at FINDLING_TEST_MEILI_URL with this checkout's "
        "code (a copy of a real index); applies the current settings to it first",
    )
    parser.add_argument("--dataset", type=Path, default=Path("data/eval/live.json"))
    parser.add_argument("--url", default=os.environ.get("FINDLING_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--token-file", type=Path, default=os.environ.get("FINDLING_TOKEN_FILE"))
    parser.add_argument("--limit", type=int, default=20, help="hits per page (the web app's)")
    parser.add_argument("--depth", type=int, default=50, help="score the first N hits of the list")
    parser.add_argument(
        "--ratio", type=float, default=None, help="semantic_ratio; default: the server's"
    )
    parser.add_argument("--json", type=Path, help="write the run to this file")
    parser.add_argument("--compare", type=Path, help="a previous --json run to compare with")
    parser.add_argument(
        "--top", action="store_true", help="show the top 3 hits of each query not ranked first"
    )
    args = parser.parse_args(argv)

    cleanup: Callable[[], None] | None = None
    if args.corpus:
        page, cases, cleanup = corpus_page(limit=args.limit, ratio=args.ratio)
    elif args.index:
        if not args.dataset.exists():
            parser.error(f"{args.dataset} does not exist (see the format in --help)")
        page = index_page(args.index, limit=args.limit, ratio=args.ratio)
        cases = load_dataset(args.dataset)
    else:
        token = os.environ.get("FINDLING_TOKEN")
        if args.token_file:
            token = Path(args.token_file).expanduser().read_text().strip()
        if not token:
            parser.error("set FINDLING_TOKEN or --token-file (a token with the search scope)")
        if not args.dataset.exists():
            parser.error(f"{args.dataset} does not exist (see the format in --help)")
        page = api_page(args.url, token, limit=args.limit, ratio=args.ratio)
        cases = load_dataset(args.dataset)
    try:
        result = run(cases, page, depth=args.depth)
    finally:
        if cleanup:
            cleanup()
    result["run"] = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "mode": "corpus" if args.corpus else "api",
        "limit": args.limit,
        "depth": args.depth,
        "ratio": args.ratio,
    }
    baseline = json.loads(args.compare.read_text()) if args.compare else None
    print_report(result, baseline, show_top=args.top)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
