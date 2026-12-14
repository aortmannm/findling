# Search relevance: diagnosis and baseline

Why relevant results rank too low, measured on a real installation and on an invented
corpus. Diagnosis only: nothing here changes ranking. Fixes land separately and append their
before/after numbers to [Results of fixes](#results-of-fixes).

The reference case is a retailer invoice in the document archive (Paperless-ngx). Below it
is called **the retailer invoice**, and its queries are written as `<retailer>`,
`<retailer> rechnung`, and so on. The real names, ids and per-query hits stay in the
git-ignored `data/eval/`.

## Summary

- For `<retailer>` alone, the invoice ties with 13 other items that carry the retailer's
  name in the title, mostly delivery and shipping mails. They all get the same score.
  Meilisearch breaks ties by internal document id, so the invoice ranks first only by luck.
  Its tie-aware rank is 7.5.
- For `<retailer> bill`, `invoice` or `receipt`, the invoice drops off the first page. Its
  keyword match counts one word of two and scores about 0.50. Vector hits score 0.78 or
  more whatever they are (here: other providers' invoices). The hybrid merge ranks the vector
  hits first. Then all but 3 meaning-only hits are cut, so the first page holds 3 to 5 hits,
  and none of them is the right one. The invoice comes after that, at rank 4 to 6.
- For `<retailer> quittung`, the invoice isn't found at all. "quittung" is the rarer word
  (33 items against 53), so the `frequency` matching strategy drops the retailer's name.
  Nothing maps Quittung, bill, invoice or receipt to Rechnung.
- Vector search alone is nearly useless on the real index: MRR 0.13. Build artefacts and
  source files with meaningless text (about three quarters of the indexed files) sit at
  0.83 to 0.92 similarity to any short query. That is above the invoice's 0.71 to 0.79.
- Correspondent and document type are indexed but can't be searched. They aren't embedded
  either.

## How to run the evaluation

```sh
# Invented corpus, throwaway index, same search code and settings as /api/v1/search:
docker run -d --rm --name findling-eval-meili -p 127.0.0.1:7701:7700 getmeili/meilisearch:v1.58.0
FINDLING_TEST_MEILI_URL=http://127.0.0.1:7701 uv run python -m bench.eval_search --corpus --top

# The real installation: a search-scope token and a private labelled dataset in data/
FINDLING_URL=http://<host>:8080 FINDLING_TOKEN_FILE=<token file> \
    uv run python -m bench.eval_search --dataset data/eval/live.json --top
```

- To measure a change on real data before it is deployed, load a copy of the real index
  (its documents with `retrieveVectors`) into the eval Meilisearch and run
  `FINDLING_TEST_MEILI_URL=http://127.0.0.1:7701 uv run python -m bench.eval_search --index
  <copy> --dataset data/eval/live.json`. It applies this checkout's index settings to the
  copy and searches it with this checkout's code and the built-in model, every source
  visible.
- `--json run.json` saves a run. `--compare baseline.json` adds a `was` column with each
  query's earlier rank. `--ratio` overrides the semantic ratio. `uv run python -m
  bench.eval_search --help` explains the dataset format.
- The corpus baseline is committed as `bench/eval-baseline-corpus.json`. The live baseline
  sits next to the dataset, in `data/eval/baseline-live.json`.
- **Ranks follow the web app's paging.** Page 1 comes first, then each next page is asked
  for at the offset of the hits shown so far (`web/src/lib/paging.ts`), up to `--depth` hits
  (default 50). `p1` is the number of hits on page 1.
- **Ties count as ties.** `seen` is the observed rank. `rank`, and every metric, is the
  average rank of the first expected item when items with equal score come in random order
  (`tie_rank`). Meilisearch orders ties by internal document id, which changes with indexing
  order. Without this the same build scored the corpus at MRR 0.79 or 0.83, depending on the
  run.
- MRR counts a miss as 0. Recall@k is the share of queries with rank ≤ k. A query can list
  several expected items, and any of them counts (for duplicates, or the same invoice
  as a document and as a mail).

### Datasets

| Set | Queries | Sources | What it covers |
|---|---|---|---|
| `bench/eval_corpus.py` (committed, invented) | 28 | archive, mail, files, recipes, photos, dashboard, smart home | 6 retailer-invoice cases, metadata-only correspondents, cross-language, meaning-only, build-artefact noise |
| `data/eval/live.json` (private, git-ignored) | 27 | Paperless, Gmail, Nextcloud, Mealie, Immich, Homepage, Home Assistant | 6 retailer-invoice cases, 11 other archive documents, recipes, albums, dashboard, an entity |

The corpus is invented because the repo is public. It reproduces the failure modes in
small: ties with retailer mails, invoice mails that are close in meaning, metadata kept only
in `extra`, and build artefacts. It reproduces them more mildly than the real index, which
holds over a thousand times as many items. Judge fixes on both sets.

## 1. Reproduction on the real installation

Version 0.1.1, built-in embedder (int8 `paraphrase-multilingual-mpnet-base-v2`, 768
dimensions), default `[search]` settings, semantic ratio 0.5. The index holds about 139k
chunks: 74 % mail, 22 % files, 3 % archive documents.

| Query | rank | seen | p1 | What ranks above it |
|---|---|---|---|---|
| `<retailer>` | 7.5 | 1 | 20 | 13 tied items with the name in the title, scored the same (0.995): delivery, shipping and order mails, a delivery note |
| `<retailer> rechnung` | 2 | 1 | 10 | tied (0.9999) with 2 order mails titled "<retailer> - Rechnung für Bestellung …" |
| `<retailer> bill` | 12.5 | 6 | 5 | page 1: one mail where "bill" matched a word prefix ("billig…"), then 4 invoice mails from other providers (0.77 to 0.79, by meaning or by a "bill…" prefix); after page 1 the invoice ties with ~20 retailer mails at 0.497 |
| `<retailer> invoice` | 10.5 | 4 | 3 | page 1: 3 order or invoice mails from other senders, by meaning (0.84 to 0.85) |
| `<retailer> receipt` | 10.5 | 4 | 3 | page 1: 3 order confirmations from other shops, by meaning (0.83) |
| `<retailer> quittung` | miss | miss | 4 | keyword list holds "quittung" items only; page 1: delivery note, a CV, two 3D-model files |

The vector side measured directly: cosine similarity of the query to the invoice's best
chunk, against the best other chunk in the index.

| Query | Invoice | Best other chunk |
|---|---|---|
| `<retailer>` | 0.710 | 0.920 (a logic-synthesis build file) |
| `<retailer> rechnung` | 0.789 | 0.828 (a logic-equation build file) |
| `<retailer> bill` | 0.768 | 0.794 (another provider's invoice mail) |

Other failures in the live set are `windshield replacement` (a miss: the German compound
word only appears in German, and vector search returns insurance mails) and
`e-vignette quittung` (rank 3, behind a file and a mail). These belong to the same causes:
the vocabulary gap and a noisy vector side.

## 2. What a Paperless document puts in the index

`connectors/paperless.py` → `ingest/pipeline.py` → `index/meilisearch.py`:

| Paperless field | In the index as | Keyword-searchable | Embedded | Notes |
|---|---|---|---|---|
| title | `title` (on every chunk) | yes (1st attribute) | yes, prefixed to every chunk | |
| OCR content | `text`, in chunks of 1000 characters with 150 overlap | yes (2nd) | yes | cut at 200,000 characters (`max_text_chars`), which an invoice never reaches |
| tags | `tags` (names) | yes (3rd, after the OCR text) | **no** | also filterable |
| correspondent | `extra.correspondent` | **no** | **no** | shown only in the result card |
| document type | `extra.document_type` | **no** | **no** | shown as `doc_type` |
| created | `date` (and `extra.created`) | no | no | filterable and sortable, not used in ranking |

Nothing is cut short in a way that matters for the reference case. The gaps are the two
metadata fields. For the reference invoice they cost little, because its title and OCR text
also name the retailer and say "Rechnung". They matter for documents whose title doesn't
name the sender. In the corpus, `autohaus beispiel wartung` ranks 5 and
`kaufhaus muster beleg` ranks 9, behind other documents.

Embedding input: each chunk is embedded as `title + "\n\n" + chunk`. That is about 250 to 350
tokens. The model was trained on sequences of at most 128 tokens, and fastembed cuts at 512
(`model_max_length`). So most of each chunk is embedded past the length the model was trained
on. This probably blurs document vectors. It is not measured here.

## 3. Meilisearch index settings (as set by `MeilisearchIndex.setup`, v1.58)

| Setting | Value | Assessment |
|---|---|---|
| searchableAttributes | `title`, `text`, `tags` | `tags` rank below the OCR body. Correspondent and document type are missing. |
| rankingRules | default: `words, typo, proximity, attributeRank, sort, wordPosition, exactness` | No custom rule, so nothing separates the archive document from the mails that tie with it. Field importance (`attributeRank`) only counts after `proximity`. |
| matchingStrategy (per query) | `frequency` | Drops the most frequent word first. Good for long questions. For `<brand> <doc-type word>` it can drop the brand (`quittung` case). |
| typoTolerance | default (1 typo from 5 letters, 2 from 9) | Not a factor in the cases seen. |
| stopWords | none | Not a factor here: queries are short. |
| synonyms | none | **Root cause** for the English and synonym queries. |
| filterableAttributes | `source, kind, tags, updated, date, item_key, chunk_no` | Fine for filtering. `kind` and `source` aren't used for ranking. |
| sortableAttributes | `updated, date` | Used only for "newest first". |
| distinctAttribute | `item_key` | One hit per item. Correct. |
| prefixSearch | `indexingTime` (default) | Prefixes of the last query word match: "bill" matches "billig…", which lifts an unrelated mail to #1 for `<retailer> bill`. |
| embedders | `default`: userProvided, 768 dimensions | Vectors come from Findling. |

## 4. The hybrid layer

- `/api/v1/search` defaults to `semantic_ratio=0.5`. A query is embedded once.
  `MeilisearchIndex.search` sends one hybrid query (keyword and vector) for page 1.
  Meilisearch merges the two lists by `_rankingScore`.
- **The two scores aren't comparable.** A keyword hit's score is a product of the ranking
  rules: matching 1 word of 2 gives about 0.49 to 0.50, even for a perfect brand match. A
  vector hit's score is its cosine similarity, and with this model almost any text scores
  0.75 or more against a short query. In the merge, every partial keyword match loses to
  every vector neighbour.
- After the merge, `_read_hits` keeps every keyword hit. Meaning-only hits must reach
  `min_similarity` (0.62), and at most `max_semantic` (3) of them stay. 0.62 is below this
  model's floor of 0.75 to 0.80, so in practice only `max_semantic` cuts. The result is a
  **short first page**: in the live set, page 1 holds 3 to 5 hits for 13 of 27 queries.
  Pages after it list the remaining keyword hits in keyword order, which is why the invoice
  shows up at rank 4 to 6 once the reader scrolls.
- No per-source or per-kind weighting and no score normalisation. Mail is 74 % of the
  index, so it dominates both keyword ties and vector neighbours.
- `score` in the API response is the raw `_rankingScore`. It mixes the two scales. For
  `<retailer> bill` an unrelated invoice shows 0.79 and the right one 0.50. A visible match
  score (sibling task) needs a normalised score, or it will mislead.

Semantic ratio on the live set (same data, same day):

| semantic_ratio | MRR | R@1 | R@3 | R@5 | R@10 |
|---|---|---|---|---|---|
| 0 (keyword only) | 0.683 | 0.593 | 0.741 | 0.741 | 0.889 |
| **0.5 (default)** | **0.716** | **0.630** | **0.778** | **0.778** | **0.815** |
| 1 (vector only) | 0.130 | 0.111 | 0.148 | 0.148 | 0.148 |

Keyword-only search puts the retailer invoice back into the top 10 for the English queries
(still tied, rank 7.5 to 8.5). It loses cross-language queries (`kürbissuppe` finds nothing).
Neither extreme is the fix. The merge is.

## Root causes, by likely impact

1. **The hybrid merge compares two unrelated scales.** Keyword scores for partial matches
   are about 0.5. Vector similarities are 0.75 or more for anything. So for any query with a
   word the document doesn't contain (`bill`, `invoice`, `receipt`), unrelated vector
   neighbours fill page 1, get cut to 3, and push the right keyword hit to rank 4 to 6 (tie
   group to 12). This affects the 3 English retailer queries and every
   "brand + doc type in another language" query. *Live evidence: p1 = 3 to 5, invoice at
   seen 4 to 6.*
2. **Ties with no tie-breaker.** All items that match the same words in the same field get
   the same score. With many mails from one sender, an archive document lands at a random
   place among them (14-way tie for `<retailer>`). Nothing in the ranking prefers the item
   whose title, tags, correspondent or document type match best. *Live: rank 7.5 for
   `<retailer>`, 2 for `<retailer> rechnung`.*
3. **No synonyms, and `frequency` can drop the important word.** Rechnung, invoice, bill,
   receipt, Quittung, Beleg and Kassenbon are unrelated words to the keyword index. When the
   document-type word is rarer than the brand, `frequency` drops the brand and the
   document vanishes. *Live: `<retailer> quittung` is a miss; `windshield replacement` is a
   miss.*
4. **A noisy vector side.** About three quarters of the indexed files are build output and
   source files (hex, JEDEC, ABEL, equation and netlist files, STL, caches). Their
   meaningless text sits near every short query (0.83 to 0.92). `min_similarity = 0.62`
   filters none of it. Vector-only MRR is 0.13. Even for the right document type, the model
   ignores the brand: other providers' invoices (0.79) beat the retailer's (0.77) for
   `<retailer> bill`.
5. **Metadata can't be searched or embedded.** Correspondent and document type sit only in
   `extra`. Tags are searchable, but rank after the OCR body and aren't embedded. This costs
   little for the reference invoice, which names the retailer in its title, but a lot for
   documents that don't. *Corpus: ranks 5 and 9 for the metadata-only queries.*
6. **Embedding input runs past the model's trained length** (about 250 to 350 tokens per
   chunk against 128). This probably blurs document vectors. It is unmeasured, so it ranks
   last.
7. **Prefix matching on the last word** ("bill" → "billig…") lifts unrelated hits to the
   top. Minor.

## Recommended fixes

In the order to try them. Run both eval sets after each fix and keep a change only if it
holds or improves both. Each fix names the root cause it addresses.

1. **Make the merge fair (1).** Stop comparing raw scores across the two lists. Options,
   cheapest first:
   - Fuse by rank in Findling. Run the keyword query and the vector query separately (two
     queries in one `/multi-search`) and merge with reciprocal-rank fusion
     (`1/(60+rank_kw) + 1/(60+rank_vec)`). A keyword hit that matches the rare word (the
     brand) then outranks a vector-only neighbour. This keeps `/api/search` free of LLM
     calls and adds one Meilisearch query. Check p95 with `bench/latency.py`.
   - Or keep Meilisearch's merge, but only let meaning-only hits onto page 1 when the
     keyword list is short or empty (for example under 5 hits). Otherwise append them after
     the keyword hits.
   - Expose a normalised `score` (the fused score scaled to 0 to 1, or the separate keyword
     and vector parts). Coordinate with the match-score task.
2. **Synonyms (3).** Set Meilisearch `synonyms` from config, with a shipped default set:
   `rechnung ↔ invoice ↔ bill`, `quittung ↔ receipt ↔ beleg ↔ kassenbon`, plus
   `rechnung → quittung, beleg` one-way if the eval supports it. Synonyms are a settings
   update: Meilisearch reindexes them itself, and Findling needs no reindex. Keep the list
   in config (owner-editable), not hard-coded.
3. **Never drop the rare word (3).** With synonyms in place, re-check `matchingStrategy`.
   Options: `last`, or keep `frequency` and add a second keyword query that requires the
   rarest word. Decide by the eval. The `quittung` case is the test.
4. **Searchable metadata (5, 2).** Add a generic SDK field (for example `Item.keywords`,
   short strings that describe the item) that connectors fill. Paperless fills it with
   correspondent and document type; others with sender, album or area. Index it as a
   searchable attribute right after `title`: `[title, keywords, tags, text]`. Include it in
   the embedding input (`title + keywords + chunk`). This keeps core free of service names.
   It needs an `INDEX_SCHEMA` bump, because the embedding input changes, so every source
   reindexes once (automatic on the next start; `findling sync --reindex` forces it).
5. **A tie-breaker (2).** After the existing rules, prefer items where more query words
   match in `title`/`keywords` (`exactness` does part of this; move `attributeRank` before
   `proximity`), then a per-kind prior. For example, add a numeric `boost` attribute
   (document > file > email by default, configurable) with a custom ranking rule
   `boost:desc` placed before `wordPosition`. Then `date:desc` as the last tie-breaker
   (newer first). Settings only; no reindex beyond Meilisearch's own.
6. **Clean the vector side (4).** In the Nextcloud connector (or the extraction step), skip
   embedding for files without prose, based on an extension allowlist and on text that is
   mostly symbols or hex. Keep them keyword-findable by name. Then tune `min_similarity`
   for the built-in model on the eval (likely about 0.80). Evaluate a stronger embedder (for
   example `multilingual-e5` with query/passage prefixes, or bge-m3 via Ollama) on the same
   sets before switching, since a switch reindexes everything.
7. **Shorter chunks for embedding (6).** Try `chunk_size` about 450 to 500 characters (within
   128 tokens with the title), or embed the first 128 tokens of each chunk on purpose.
   Measure the corpus and live sets and the index size. This changes the embedding input,
   so it needs an `INDEX_SCHEMA` bump.
8. **Prefix search (7).** Only if it still shows after fixes 1 to 5: `prefixSearch:
   disabled` would also break search-as-you-type, so prefer leaving it.

Target for the follow-up task: the retailer invoice ranks in the top 3 for `<retailer>`,
`<retailer> rechnung`, `<retailer> bill` and `<retailer> invoice`. MRR and R@5 rise on both
sets, with no query dropping by more than 2 ranks unless the reason is stated.

## Baseline

Recorded 2026-12-14 at commit `8497eb7` (0.1.1+). The live run used the production server,
`limit=20`, `depth=50`.

| Set | Queries | MRR | R@1 | R@3 | R@5 | R@10 |
|---|---|---|---|---|---|---|
| Invented corpus (`--corpus`) | 28 | 0.741 | 0.643 | 0.821 | 0.929 | 0.964 |
| Live installation (`data/eval/live.json`) | 27 | 0.716 | 0.630 | 0.778 | 0.778 | 0.815 |

The 6 retailer-invoice queries alone: live tie-aware ranks 7.5, 2, 12.5, 10.5, 10.5 and a
miss. Corpus ranks 5, 1, 3, 3, 4 and 3.

Corpus per query (from `bench/eval-baseline-corpus.json`); each line shows the tie-aware
rank, then the query:

```
  5 nordhaus                 3 nordhaus quittung        1 lohnsteuerbescheinigung 2021
  1 nordhaus rechnung        5 autohaus beispiel wartung 2 income tax return 2019
  3 nordhaus bill            9 kaufhaus muster beleg    2 smoke detector inspection
  3 nordhaus invoice         1 zahnarzt rechnung        1 carrot soup / karottensuppe
  4 nordhaus receipt         1 dentist invoice          1 chai / lemon tart / porto städtetrip
  1 hausratversicherung      1 home contents insurance  - crete holiday (miss)
  1 fahrrad rechnung         1 bike purchase invoice    1 reverse proxy / backup server
  1 wohnzimmer temperatur    1 living room temperature  1 postgresql praktikumsbericht
```

## Results of fixes

Fixes append their before/after table here; use `--compare` against the baselines above.

### Fix 1: synonyms, searchable metadata, ordered ties

Recorded 2026-12-14. The live numbers come from a copy of the production index (all
138,774 chunks with their vectors, read with `documents/fetch`) loaded into the local eval
Meilisearch and searched with this checkout's code: `bench.eval_search --index <copy>`.
On that copy, main's code reproduces the live baseline exactly (MRR 0.716, R@5 0.778, every
query's rank), so the numbers compare.

| Step | Corpus MRR | Corpus R@5 | Live MRR | Live R@1 | Live R@5 | Live R@10 |
|---|---|---|---|---|---|---|
| Baseline | 0.741 | 0.929 | 0.716 | 0.630 | 0.778 | 0.815 |
| + synonyms | 0.838 | 0.929 | 0.780 | 0.630 | 0.926 | 0.963 |
| + `keywords` (correspondent, document type) | 0.900 | 0.964 | 0.780 | 0.630 | 0.926 | 0.963 |
| **+ ties ordered by source (all kept)** | **0.917** | **0.964** | **0.889** | **0.815** | **0.963** | **0.963** |

The retailer-invoice queries, tie-aware rank before → after:

| Query | Live | Corpus |
|---|---|---|
| `<retailer>` | 7.5 → 1.5 | 5 → 1.5 |
| `<retailer> rechnung` | 2 → 1 | 1 → 1 |
| `<retailer> bill` | 12.5 → 1 | 3 → 1 |
| `<retailer> invoice` | 10.5 → 1 | 3 → 1 |
| `<retailer> receipt` | 10.5 → 1 | 4 → 1 |
| `<retailer> quittung` | miss → 1 | 3 → 1 |

`<retailer>` stays at 1.5 because the invoice ties with the retailer's delivery note in the
file store, which is the only other source with one hit in that tie. Metadata-only
correspondents in the corpus: `autohaus beispiel wartung` 5 → 1, `kaufhaus muster beleg`
9 → 1.

**What changed** (all through code and config, see "Reindexing" below):

1. **Synonyms** (root cause 3). `[index] synonyms`, default one group: rechnung, invoice,
   bill, quittung, receipt, beleg, kassenbon. `MeilisearchIndex.setup` writes them on every
   start. With synonyms, `<retailer> bill` matches both words of the invoice, so its keyword
   score (about 0.99) is above every vector neighbour again. The hybrid merge (root cause 1)
   stops mattering for these queries. `frequency` now drops the document-type word, which is
   frequent, and keeps the brand. That fixes `quittung`.
2. **`Item.keywords`** (root cause 5). A new SDK field for short words that say what an
   item is or who it is from. The Paperless connector fills it with the correspondent and
   the document type. It is searchable right after the title:
   `searchableAttributes = [title, keywords, tags, text]`, so tags also move ahead of the
   OCR text.
3. **Ordered ties** (root cause 2). `findling.index.ties.spread_ties` orders each run of
   hits with the same score by source: the sources with the fewest hits in the run come
   first. One archived document then comes before a sender's twelve mails. Scores step
   down by at most 1e-6 per group so they still agree with the order. Hits whose order is
   still arbitrary (same source, or sources with as many hits) keep equal scores, so
   `tie_rank` stays honest. This works per page.

**Tried and dropped:**

| Change | Effect | Why dropped |
|---|---|---|
| Keywords in the embedding input (`title + keywords + chunk`) | live: no change; corpus: `bike purchase invoice` 1 → 6 | The words "Rechnung" and a company name pulled every invoice's vector toward the query. The keyword field alone gives the gain. |
| `min_similarity` 0.62 → 0.80 | live: no change; corpus MRR 0.917 → 0.863 | Cuts the right meaning-only hits for 2 cross-language queries. |
| `semantic_ratio` 0.3 / 0.7 (default stays 0.5) | live 0.889 / 0.258; corpus 0.855 / 0.715 | 0.5 is best on both sets. |

The rank-fusion merge (recommended fix 1) is not built. With synonyms the known merge
failures are gone, and the copy has no query left that it would fix. Fixes 6 to 8 (vector
noise, shorter chunks, prefix search) stay open.

**Regressions:** a recipe query on the live set goes from 2.3 to 3 (below the 2-rank limit).
Two recipes tie with one mail, after a better-scored mail. Mail has fewer hits in that tie,
so its mail now comes first. This is the cost of a rule that doesn't know which source
the reader wants. No other query in either set got worse. Still failing, unchanged: the German compound
for `windshield replacement` (live, miss), `e-vignette quittung` (live, 3) and
`crete holiday` (corpus, miss). These need a better vector side (root cause 4).

**Latency:** the same number of Meilisearch queries as before. The median eval query
(embedding plus every page) took 98 ms after and 122 ms before, on the same local copy.

**Reindexing:** none needed, and no `INDEX_SCHEMA` bump. Synonyms and the new
`searchableAttributes` are index settings. Findling writes them at start, and then
Meilisearch rebuilds its keyword structures in the background (a few minutes for about
140k chunks; search keeps working). Paperless documents get `keywords` on the next daily
full sync, because their content hash changes. For it to happen at once, run
`findling sync <paperless source> --full`. Vectors don't change, so nothing is embedded
again.

Corpus run: `bench/eval-fixes-corpus.json`.
