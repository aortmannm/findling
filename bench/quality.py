"""EN↔DE retrieval quality of an embedder on the invented corpus (vector search only).

uv run python -m bench.quality                         # built-in model
uv run python -m bench.quality --ollama http://127.0.0.1:11434 --model bge-m3
"""

import argparse
import math
import time

from bench.corpus import DOCS, QUERIES
from findling.embed.base import Embedder
from findling.embed.builtin import BuiltinEmbedder
from findling.embed.ollama import OllamaEmbedder


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def evaluate(embedder: Embedder) -> dict[str, float]:
    # Same input shape as the ingest pipeline: title, blank line, chunk text.
    vectors = embedder.embed_documents([f"{d.title}\n\n{d.text}" for d in DOCS])
    embedder.embed_query("warm-up")
    ranks, seconds = [], []
    for query in QUERIES:
        started = time.perf_counter()
        q = embedder.embed_query(query.text)
        seconds.append(time.perf_counter() - started)
        order = sorted(range(len(DOCS)), key=lambda i: -_cosine(q, vectors[i]))
        ranks.append([DOCS[i].id for i in order].index(query.expected) + 1)
    seconds.sort()
    return {
        "recall@1": sum(r == 1 for r in ranks) / len(ranks),
        "recall@3": sum(r <= 3 for r in ranks) / len(ranks),
        "mrr": sum(1 / r for r in ranks) / len(ranks),
        "query_ms_p50": seconds[len(seconds) // 2] * 1000,
        "query_ms_max": seconds[-1] * 1000,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ollama", help="Ollama URL; default: the built-in model")
    parser.add_argument("--model", default=None)
    args = parser.parse_args()
    embedder: Embedder
    if args.ollama:
        config = OllamaEmbedder.Config(url=args.ollama, model=args.model or "bge-m3")
        embedder = OllamaEmbedder(config)
    else:
        options = {"model": args.model} if args.model else {}
        embedder = BuiltinEmbedder(BuiltinEmbedder.Config(**options))
    result = evaluate(embedder)
    print(f"{embedder.id}  ({len(DOCS)} docs, {len(QUERIES)} cross-language queries)")
    for key, value in result.items():
        print(f"  {key:13} {value:.3f}" if "ms" not in key else f"  {key:13} {value:.1f}")


if __name__ == "__main__":
    main()
