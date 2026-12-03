"""End-to-end latency of /api/v1/search: query embedding plus one Meilisearch query.

    FINDLING_TEST_MEILI_URL=http://127.0.0.1:7701 FINDLING_TEST_MEILI_KEY=... \\
        uv run python -m bench.latency --items 5000

Indexes copies of the invented corpus into a throwaway index, then times every
benchmark query (after a warm-up) through the real FastAPI app.
"""

import argparse
import math
import os
import statistics
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from bench.corpus import DOCS, QUERIES
from findling.api.app import create_app
from findling.config import Settings
from findling.embed.builtin import BuiltinEmbedder
from findling.index.meilisearch import MeilisearchIndex
from findling.ingest.extract import Extractors
from findling.ingest.pipeline import Pipeline
from findling.runtime import Runtime
from findling.sdk import Item
from findling.state import StateStore
from findling.sync import SyncEngine


def _percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(share * len(ordered)) - 1)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--items", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()

    index_name = f"bench-{uuid.uuid4().hex[:8]}"
    index = MeilisearchIndex(
        MeilisearchIndex.Config(
            url=os.environ.get("FINDLING_TEST_MEILI_URL", "http://127.0.0.1:7700"),
            api_key=os.environ.get("FINDLING_TEST_MEILI_KEY"),
            index_name=index_name,
        )
    )
    embedder = BuiltinEmbedder(
        BuiltinEmbedder.Config(cache_dir=Path.home() / ".cache" / "findling-test-models")
    )
    with tempfile.TemporaryDirectory() as tmp:
        state = StateStore(Path(tmp) / "state.sqlite")
        pipeline = Pipeline(index, embedder, state)
        pipeline.prepare()
        started = time.perf_counter()
        for n in range(args.items):
            doc = DOCS[n % len(DOCS)]
            pipeline.upsert(
                "bench",
                Item(
                    id=str(n),
                    kind="note",
                    title=f"{doc.title} ({n // len(DOCS)})",
                    text=doc.text,
                    url=f"http://bench.example/{n}",
                    updated=datetime(2026, 1, 1, tzinfo=UTC),
                ),
            )
        index.wait_for_tasks()
        print(f"indexed {args.items} items in {time.perf_counter() - started:.0f}s")

        runtime = Runtime(
            settings=Settings(data_dir=Path(tmp)),
            state=state,
            index=index,
            embedder=embedder,
            extractors=Extractors([]),
            connectors={},
            engine=SyncEngine(pipeline, state),
        )
        total, embed, search = [], [], []
        with TestClient(create_app(lambda: runtime, background_sync=False)) as client:
            for query in QUERIES[:3]:
                client.get("/api/v1/search", params={"q": query.text})  # warm-up
            for _ in range(args.repeats):
                for query in QUERIES:
                    t0 = time.perf_counter()
                    response = client.get("/api/v1/search", params={"q": query.text})
                    total.append((time.perf_counter() - t0) * 1000)
                    parts = dict(
                        p.strip().split(";dur=")
                        for p in response.headers["Server-Timing"].split(",")
                    )
                    embed.append(float(parts["embed"]))
                    search.append(float(parts["index"]))
            index._call("DELETE", f"/indexes/{index_name}")

    print(f"{len(total)} searches over {args.items} items, embedder {embedder.id}")
    for name, values in (("end to end", total), ("embed", embed), ("index", search)):
        print(
            f"  {name:10}  p50 {statistics.median(values):6.1f} ms"
            f"  p95 {_percentile(values, 0.95):6.1f} ms  max {max(values):6.1f} ms"
        )


if __name__ == "__main__":
    main()
