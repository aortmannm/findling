# Benchmarks

Fixed, invented data in [`bench/corpus.py`](../bench/corpus.py): 44 short and long
notes, half German and half English, 44 queries that are each written in the
other language (or with other words) than their target, and 10 queries the notes
can't answer. (The model comparison below ran on the first 24 notes and queries.) Run them again before and
after changing the embedder, chunking or ranking.

```sh
uv run python -m bench.quality                                   # built-in default
uv run python -m bench.quality --model <fastembed model>
uv run python -m bench.quality --ollama http://127.0.0.1:11434 --model bge-m3
uv run python -m bench.latency --items 3000                       # needs Meilisearch
uv run python -m bench.relevance                                 # needs Meilisearch
uv run python -m bench.eval_search --corpus                      # needs Meilisearch
```

`bench.eval_search` scores hybrid ranking end to end (MRR, Recall@1/3/5/10, each query's
rank). It runs on a multi-source invented corpus (`bench/eval_corpus.py`) or against a running
server with a private labelled dataset. Its baseline and the ranking problems it tracks are
in [search-relevance-diagnosis.md](search-relevance-diagnosis.md).

## EN↔DE retrieval (vector search only)

Measured 2026-11-29 on a 6-core x86 CPU, no GPU.

| Model | Runs | Dims | Download | Recall@1 | Recall@3 | MRR | Query embed p50 |
|---|---|---|---|---|---|---|---|
| `paraphrase-multilingual-mpnet-base-v2` | built in | 768 | 1.0 GB | **1.00** | **1.00** | **1.00** | 12.6 ms |
| `bge-m3` | Ollama (CPU) | 1024 | 1.2 GB | 0.96 | 0.96 | 0.97 | 28.4 ms |
| `paraphrase-multilingual-MiniLM-L12-v2` | built in | 384 | 0.22 GB | 0.79 | 0.83 | 0.83 | 3.1 ms |
| `multilingual-e5-small` | built in | 384 | 0.47 GB | 0.54 | 0.79 | 0.68 | 4.4 ms |

### int8 weights (2026-12-03)

The same model with int8 weights (`onnx/model_quantized.onnx` from the
Xenova repository) against the float32 original. Quality: `bench.quality` on all
44 notes and queries. Speed and memory: 64 invented chunks of about 1,000
characters, 2 ONNX threads, the same machine.

| Model | Recall@1 | Recall@3 | MRR | Query p50 | CPU per chunk | Peak RAM | Download |
|---|---|---|---|---|---|---|---|
| mpnet-base float32 | 0.89 | 0.98 | 0.932 | 11.4 ms | 0.49 s | 1.8 GB | 1.1 GB |
| **mpnet-base int8** | **0.89** | **0.98** | **0.927** | **5.2 ms** | **0.15 s** | **0.7 GB** | **0.28 GB** |
| multilingual-e5-small int8 | 0.59 | 0.75 | 0.685 | — | 0.07 s | 0.6 GB | 0.12 GB |

**Decision:** the default is now the int8 build
(`paraphrase-multilingual-mpnet-base-v2-int8`): the same retrieval quality, a
third of the CPU time per chunk, which is most of what indexing costs, and less
than half the memory. The float32 model stays selectable as
`sentence-transformers/paraphrase-multilingual-mpnet-base-v2`. The table above
was measured with float32.

**Earlier decision:** the built-in default is `paraphrase-multilingual-mpnet-base-v2`. It
needs no model server, matches `bge-m3` on this set and embeds a query in about
13 ms on a CPU. `bge-m3` through Ollama stays the option for a GPU and for longer
chunks (8k tokens versus 512). `MiniLM-L12` is the candidate for the phone's
offline model. The set is small; extend it with more invented cases before the
next decision.

## Memory of the built-in embedder

The server process holds the main model and, with the offline copy on, the phone's
small model. Each takes about 0.6 GB once loaded. Measured with both models, 2 ONNX
threads, 12 rounds of 48 invented chunks (mixed lengths, up to about 1,000
characters), the offline model embedding the same chunks at the same time:

| Variant | Peak RSS | Indexing time |
|---|---|---|
| `batch_size` 16 (old default) | 1.82 GB | 122 s |
| `batch_size` 4 | 1.42 GB | 109 s |
| **`batch_size` 1** | **1.33 GB** | **75 s** |
| ONNX memory arena off, batch 16 | 1.62 GB (1.26 GB after) | 174 s |
| `MALLOC_ARENA_MAX=2`, batch 16 | 1.79 GB | 125 s |

With chunks of equal length, batch 1 still took 95 s against 114 s for batch 16.
**Decision:** `batch_size` defaults to 1. A batch is padded to its longest chunk, and
ONNX keeps the memory of the largest batch it ever ran. Turning the arena off costs
too much speed, and capping glibc arenas made no difference. The offline model is
released when its queue is empty; `malloc_trim` then gives its 0.6 GB back to the OS
(without it, glibc kept about 0.4 GB).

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
IndexedDB copy by keyword plus `paraphrase-multilingual-MiniLM-L12-v2` running
in the browser, int8 item vectors. Same 24 queries.

| Recall@1 | Recall@3 |
|---|---|
| 0.79 | 0.83 |

The keyword index over a copy of 33,000 items (9.3 million words, 207,000 different
ones; invented text), measured in Node on a server CPU:

| | MiniSearch (until 0.5.0) | Own index |
|---|---|---|
| Build | 13 s | 2.8 s |
| Memory | 438 MB | 45 MB |
| Load a stored index | 2.3 s | 0.16 s |

Both find the same number of items for 200 of 200 random queries, and their top tens agree
to 99.9%. In Chromium with the page's CPU slowed down four times and a server that
never answers, the first search takes 1.9 s (1.5 s of it waiting for the server), the next
ones 0.2 s including the typing delay.

Equal to the model's own score on the server (vector search only), so int8
storage and the keyword blend cost nothing here.

## Hiding weak matches

Hybrid search used to return 20 hits for every query, because the vector half
always finds *something*. Similarity alone can't separate right from wrong:
with the built-in model a correct cross-language match can score 0.66 and a
nonsense query's best guess 0.68. So the cutoff treats the two halves apart:

- hits that **matched words** always stay;
- hits found **only by meaning** need a similarity of at least `min_similarity`,
  and at most `max_semantic` of them are shown.

`bench.relevance`, 44 queries with an answer and 10 without, hybrid search,
built-in model:

| Rule | Right item first | Right item in top 3 | Results (answerable) | Results (no answer) |
|---|---|---|---|---|
| Before: no cutoff | 0.89 | 0.98 | 20.0 | 20.0 |
| **After: `min_similarity` 0.62, `max_semantic` 3** | **0.89** | **0.98** | **2.9** | **2.0** |
| Stricter: 0.66, 3 | 0.84 | 0.93 | 2.6 | 0.8 |
| Stricter: 0.70, 3 | 0.80 | 0.89 | 2.1 | 0.2 |

The default keeps every right answer the search found before and cuts the lists
from 20 to about 3 results. Stricter floors also empty the no-answer lists, but
start to drop right answers. Both values are in `[search]` in `seekloft.toml`;
similarity depends on the model, so run `bench.relevance` again after switching.
