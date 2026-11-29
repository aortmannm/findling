# Benchmarks

Fixed, invented data in [`bench/corpus.py`](../bench/corpus.py): 24 short and long
notes, half German and half English, and 24 queries that are each written in the
other language (or with other words) than their target. Run them again before and
after changing the embedder, chunking or ranking.

```sh
uv run python -m bench.quality                                   # built-in default
uv run python -m bench.quality --model <fastembed model>
uv run python -m bench.quality --ollama http://127.0.0.1:11434 --model bge-m3
uv run python -m bench.latency --items 3000                       # needs Meilisearch
```

## EN↔DE retrieval (vector search only)

Measured 2026-11-29 on a 6-core x86 CPU, no GPU.

| Model | Runs | Dims | Download | Recall@1 | Recall@3 | MRR | Query embed p50 |
|---|---|---|---|---|---|---|---|
| `paraphrase-multilingual-mpnet-base-v2` | built in | 768 | 1.0 GB | **1.00** | **1.00** | **1.00** | 12.6 ms |
| `bge-m3` | Ollama (CPU) | 1024 | 1.2 GB | 0.96 | 0.96 | 0.97 | 28.4 ms |
| `paraphrase-multilingual-MiniLM-L12-v2` | built in | 384 | 0.22 GB | 0.79 | 0.83 | 0.83 | 3.1 ms |
| `multilingual-e5-small` | built in | 384 | 0.47 GB | 0.54 | 0.79 | 0.68 | 4.4 ms |

**Decision:** the built-in default is `paraphrase-multilingual-mpnet-base-v2`. It
needs no model server, matches `bge-m3` on this set and embeds a query in about
13 ms on a CPU. `bge-m3` through Ollama stays the option for a GPU and for longer
chunks (8k tokens versus 512). `MiniLM-L12` is the candidate for the phone's
offline model. The set is small; extend it with more invented cases before the
next decision.

## Search latency

`/api/v1/search` through the real FastAPI app, built-in default model, Meilisearch
v1.58 in Docker on the same machine, 3,000 items, 24 queries × 5 runs after a
warm-up.

| Part | p50 | p95 | max |
|---|---|---|---|
| End to end | 56.0 ms | **60.1 ms** | 62.8 ms |
| Query embedding | 9.8 ms | 11.3 ms | 20.7 ms |
| Meilisearch hybrid query | 44.7 ms | 46.9 ms | 48.1 ms |

Target: p95 below 150 ms. Met.

## Offline search on the phone

The web app with the server switched off (Playwright, Chromium), searching its
IndexedDB copy with MiniSearch plus `paraphrase-multilingual-MiniLM-L12-v2` running
in the browser, int8 item vectors. Same 24 queries.

| Recall@1 | Recall@3 |
|---|---|
| 0.79 | 0.83 |

Equal to the model's own score on the server (vector search only), so int8
storage and the keyword blend cost nothing here.
