"""How long result lists are, and whether the right item survives, under cutoff rules.

    FINDLING_TEST_MEILI_URL=http://127.0.0.1:7701 FINDLING_TEST_MEILI_KEY=... \\
        uv run python -m bench.relevance

Indexes the invented corpus, runs every benchmark query and the no-answer queries
through hybrid search (20 hits, with Meilisearch's ranking details), then scores
cutoff rules: hits that matched keywords always stay; hits found only by meaning
must reach a similarity floor, and at most ``max_semantic`` of them stay.
"""

import itertools
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bench.corpus import DOCS, NO_ANSWER, QUERIES
from findling.embed.builtin import BuiltinEmbedder
from findling.index.base import SearchQuery
from findling.index.meilisearch import MeilisearchIndex
from findling.ingest.pipeline import Pipeline
from findling.sdk import Item
from findling.state import StateStore


def main() -> None:
    name = f"relevance-{uuid.uuid4().hex[:8]}"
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
            "notes",
            Item(
                id=doc.id,
                kind="note",
                title=doc.title,
                text=doc.text,
                url=f"http://notes.example/{doc.id}",
                updated=datetime(2026, 1, 1, tzinfo=UTC),
            ),
        )
    pipeline.flush()

    def hits(text: str) -> list[Any]:
        query = SearchQuery(
            text=text, vector=embedder.embed_query(text), limit=20, visible=frozenset({"notes"})
        )
        return index.search(query).hits  # no cutoff: the rules below are applied here

    answerable = [(q.expected, hits(q.text)) for q in QUERIES]
    unanswerable = [hits(q) for q in NO_ANSWER]
    index._call("DELETE", f"/indexes/{name}")

    def apply(found: list[Any], floor: float, max_semantic: int) -> list[str]:
        kept, semantic = [], 0
        for hit in found:
            if hit.keyword_match:
                kept.append(hit.item_id)
            elif (hit.score or 0) >= floor and semantic < max_semantic:
                kept.append(hit.item_id)
                semantic += 1
        return kept

    print(f"{len(answerable)} queries with an answer, {len(unanswerable)} without")
    print("floor  max_sem | right first | right in top 3 | list length (answer) | (no answer)")
    for floor, max_semantic in itertools.product(
        (0.0, 0.6, 0.62, 0.64, 0.66, 0.68, 0.7), (20, 5, 3, 2)
    ):
        lists = [(e, apply(f, floor, max_semantic)) for e, f in answerable]
        none = [apply(f, floor, max_semantic) for f in unanswerable]
        first = sum(k[:1] == [e] for e, k in lists) / len(lists)
        top3 = sum(e in k[:3] for e, k in lists) / len(lists)
        length = sum(len(k) for _, k in lists) / len(lists)
        empty_length = sum(len(k) for k in none) / len(none)
        print(
            f"{floor:5.2f}  {max_semantic:7d} | {first:11.2f} | {top3:14.2f} |"
            f" {length:20.1f} | {empty_length:11.1f}"
        )


if __name__ == "__main__":
    main()
