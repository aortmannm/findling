# Architecture

This is the target design. Anything marked *open* is still to be decided by a
spike, not by guessing.

## Components

| Component | Role |
|---|---|
| **Connectors** | One per service. Read-only. Full sync once, then incremental updates. Each yields `Item`s (see [CONNECTORS.md](CONNECTORS.md)) |
| **Ingest** | Extracts text (Tika or `pypdf`/`python-docx`, OCR only when a PDF has no text layer), splits it into chunks, hashes each chunk so unchanged text is never re-embedded |
| **Embedder** | Calls an embedding model through the Ollama HTTP API. Default: a multilingual model (`bge-m3`, 1024 dims). Any OpenAI-compatible `/v1/embeddings` server also works |
| **Index** | Meilisearch with hybrid search: keyword (typo-tolerant) and vector, combined with a semantic ratio. Holds items and chunks with their deep links |
| **API** | FastAPI. `/api/search` (as-you-type), `/api/ask` (optional LLM answer with cited sources), `/api/hooks/<connector>` (webhooks), `/api/offline/bundle` (the phone copy), `/api/status` |
| **Web app** | Static SvelteKit build served by the API. One search box, results grouped by source, filters by source, type and date. Installable PWA |

## Search path (must stay fast)

1. The browser sends the query after a short debounce (~120 ms).
2. The API embeds the query (one call, 20–50 ms on a GPU, ~100 ms on a CPU) and
   runs one hybrid Meilisearch query (<20 ms).
3. Results come back with title, snippet with highlights, source, date and the
   deep link.

No LLM is involved. `/api/ask` is a separate button and may take seconds.

## Freshness

| Mechanism | Used when | Delay |
|---|---|---|
| Webhook | The service can call a URL on change (Paperless workflows, Nextcloud webhook_listeners, Home Assistant automations) | seconds |
| Incremental poll | The service has a "changed since" filter, an ETag or a modification time | interval, default 60 s |
| Full reconcile | Nightly, to catch deletions and missed events | — |

Each connector stores a cursor (last timestamp, ETag, sync token) in the state
database, so a restart continues where it stopped.

## Offline on the phone

The PWA keeps a copy of the index in IndexedDB and searches it locally when the
server can't be reached.

- **What is synced:** title, deep link, source, date and the full text of every
  item (expected tens of MB in total), plus one **binary-quantised** vector per
  chunk (1024 dims → 128 bytes). A 30,000-chunk index is then about 4 MB of
  vectors.
- **Keyword search offline:** an in-browser full-text index (MiniSearch or
  FlexSearch, *open*).
- **Semantic search offline:** the query has to be embedded on the phone, so the
  offline tier needs a small multilingual model that runs in the browser
  (transformers.js / ONNX, e.g. `multilingual-e5-small`, about 100 MB once).
  Its vectors are not compatible with the server model's, so the server computes
  a second, small vector per chunk for the bundle. *Open:* whether one small
  model everywhere is good enough, which would remove the second vector.
- **Originals offline:** only on demand. The user can pin a document, and the PWA
  then stores the file itself. Everything else opens via its link once online.
- **Sync:** delta bundles by sequence number, so a sync after a day moves only
  what changed.
- **HTTPS:** a service worker needs a trusted certificate. A self-signed LAN
  certificate is not enough. Recommended: a Tailscale `*.ts.net` certificate,
  or a certificate from your own CA installed on the phone.

## Privacy and security

- Every connector uses a **dedicated read-only account or token** where the
  service supports it.
- The index is a copy of private data. The server listens on the LAN/VPN only;
  the docs never suggest exposing it publicly.
- Secret stores (password managers) have no connector and never will.
- Per-connector exclusions (paths, tags, entity domains) are part of the config.
- The offline bundle on a phone is as sensitive as the index. *Open:* encrypting
  it at rest with a key derived from a PIN.

## Stack

Python 3.12 + FastAPI + uv for the server and connectors; SvelteKit (static)
+ TypeScript for the web app; Meilisearch; Ollama. One `compose.yaml`.

## Extension points

The core only knows interfaces. Each one is a plugin type, registered through
Python entry points (`recallo.connectors`, `recallo.extractors`,
`recallo.embedders`, `recallo.index`, `recallo.answerers`), so a third-party
package can add one without changing Recallo itself.

| Interface | Built-in | Possible later |
|---|---|---|
| Connector | Paperless, Nextcloud, Keep, … | Any service with an API |
| Extractor | PDF, Office, text, Markdown | EPUB, email (`.eml`), audio transcripts |
| Embedder | Ollama, OpenAI-compatible | In-process ONNX |
| Index | Meilisearch | Typesense, SQLite + sqlite-vec for tiny setups |
| Answerer | Ollama chat | Any OpenAI-compatible chat server |
