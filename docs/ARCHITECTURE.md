# Architecture

This is the target design. Anything marked *open* is still to be decided by a
spike, not by guessing.

## Components

| Component | Role |
|---|---|
| **Connectors** | One per service. Read-only. Full sync once, then incremental updates. Each yields `Item`s (see [CONNECTORS.md](CONNECTORS.md)) |
| **Ingest** | Extracts text (Tika or `pypdf`/`python-docx`, OCR only when a PDF has no text layer), splits it into chunks, hashes each chunk so unchanged text is never re-embedded |
| **Embedder** | Default: **built in**, a small multilingual model running in-process on the CPU (`fastembed`/ONNX, `paraphrase-multilingual-mpnet-base-v2` with int8 weights, chosen by the [benchmark](BENCHMARKS.md)), so Findling works without any model server. Optional: Ollama (e.g. `bge-m3` on a GPU) or any OpenAI-compatible `/v1/embeddings` server. Findling computes all vectors itself and hands them to the index |
| **Index** | Meilisearch with hybrid search: keyword (typo-tolerant) and vector, combined with a semantic ratio. Holds items and chunks with their deep links |
| **API** | FastAPI, versioned under `/api/v1`: `search` (as-you-type), `hooks/<source>` (webhooks), `status`, `health`, the setup API (`connectors`, `connectors/<type>/check`, `discover`); `ask` (optional LLM answer with cited sources, streamed), `offline/bundle` and `offline/model` (the phone copy), `items/<source>/<id>/original`. Errors: one shape with stable codes ([API.md](API.md)) |
| **Web app** | Static SvelteKit build served by the API. One search box, results grouped by source, filters by source and time range (kept in the URL, so back and bookmarks work). Installable PWA |

## Search path (must stay fast)

1. The browser sends the query after a short debounce (~120 ms).
2. The API embeds the query (one call, 20–50 ms on a GPU, ~100 ms on a CPU) and
   sends one Meilisearch request (<30 ms) with two queries: the hybrid query for
   the hits, and a keyword-only count of the matching items per source.
3. Results come back with title, snippet with highlights, source, date and the
   deep link, 20 at a time, with the per-source totals for the filter chips.
   Scrolling to the end loads the next page (`offset`). The order is stable:
   the first page is the hybrid ranking (with at most `max_semantic` hits
   found only by meaning), then every other keyword match in keyword order.
   Meilisearch's hybrid ranking itself can't be paged: deep down it is all
   meaning, and it leaves out keyword matches.

**Filters** are part of the index query, applied before ranking and counting, so
the totals and pages cover exactly the filtered set: `source` and a time range
(`from`, `to`; a date means its whole day, a time needs a UTC offset). The range
applies to each item's date: its own `date`, else `updated`. Items without any
date are left out while a range is active, unless `undated=true`. The web app
offers presets (last 7 or 30 days, this or last year, earlier years) and custom
days; presets stay relative in the URL (`range=30d`) and are turned into absolute
times in the browser's time zone when a search is sent. An empty query with a
range lists the items in it, newest first, without embedding anything. Index
backends get the filters as one `SearchFilters` value.

No LLM is involved. `/api/v1/ask` is a separate button and may take seconds: it
takes the best hybrid hits plus the best keyword-only hits (a question is mostly
filler words, which would push a rare exact term down), sends them numbered to the
answerer plugin (Ollama by default) and streams the answer, which cites them as
`[n]`. It takes the same `sources`, `from`, `to` and `undated` as the search, and
the web app sends the filters that are active. The web app turns each `[n]` into a link to the item.

## Workspaces

A workspace collects what belongs to one application: references to indexed items,
the job ad, company notes and saved searches. It lives in `auth.sqlite`, as it can't
be rebuilt from the sources, and is private to one user.

- **Items are references** (`source`, `item_id`, a role). Limiting a search to a
  workspace adds them to the index filter (`SearchFilters.items`, on top of
  `visible`), so ranking, totals and paging work as for any filter, and nothing is
  re-indexed. The title is stored only to name an item that left the index.
- **Its own texts are not indexed.** A limited search looks through the job ad and the
  notes for all query words and returns them beside the hits (`workspace_matches`).
  Ask always gets the best-matching part of each.
- **Saved searches** keep the search page's URL parameters, so "last 30 days" stays
  relative.
- **Offline**, the phone keeps the list with the offline copy and applies the same
  filter to a local search. Changes need the server.

## Freshness

| Mechanism | Used when | Delay |
|---|---|---|
| Webhook | The service can call a URL on change (Paperless workflows, Nextcloud webhook_listeners, Home Assistant automations) | seconds |
| Incremental poll | The service has a "changed since" filter, an ETag or a modification time | interval, default 60 s |
| Full reconcile | Daily by default (`full_sync_every`), to catch deletions and missed events; skipped by connectors whose change feed reports deletions (Gmail) | — |

Each connector stores a cursor (last timestamp, ETag, sync token) in the state
database, so a restart continues where it stopped. A long first sync (a mailbox)
yields bookmarks every few hundred items; after a restart it continues from the
last one, and what it indexed before still counts for reconcile. A cursor the
service no longer accepts (`CursorExpiredError`) leads to a full sync. Sources sync in parallel
(`ingest.parallel_sources`, default 3), so a long first sync doesn't hold up the
others; embedding runs one batch at a time, and search queries never wait for it.

Index writes are batched per source: the Meilisearch backend sends the chunks of
many items in one request and cuts the surplus chunks of changed items in one
delete, with at most a few tasks queued (`index.max_queued_tasks`), so a slow
index slows the sync instead of piling up work. One source's writes are never
sent or waited for by another source's sync. A sync hands a batch to the index
every 1,000 items (`Index.send`) and waits only for the batch before it, so the
index applies one batch while the next is embedded. An item counts as indexed
only after the index confirmed its batch; a bookmark is stored once everything
before it is confirmed, a cursor only after every write is. A failed batch stops
that sync with an error, and the next sync writes those items again.

## Upgrades: schema versions

Each stored format carries a version, so an update can change it safely:

- **SQLite files** (`state.sqlite`, `auth.sqlite`): `PRAGMA user_version` counts
  the migrations applied. Each store keeps an ordered `_MIGRATIONS` list
  (`findling.migrations`); at start the missing ones run in one transaction, so a
  failed upgrade leaves the file as it was. A file from a newer Findling is
  refused. Migration 1 is the schema from before versioning, so old files are
  adopted as they are. To change a schema, append a migration; never edit one
  that has shipped. No Alembic: two small files don't need it.
- **Index documents:** `INDEX_SCHEMA` (`findling.index.base`) is stored in the
  state database. When an update bumps it, the index is emptied and every source
  syncs again in full, as after a new embedder.
- **Offline bundle:** `offline.FORMAT`, part of the epoch (see below).

## Offline on the phone

The PWA keeps a copy of the index in IndexedDB and searches it locally when the
server can't be reached.

- **What is synced:** title, deep link, source, kind, date, tags and the text of
  every item (cut at `offline.max_text_chars`, default 20,000), plus one vector per
  item from the small model below, normalised and stored as int8 (384 bytes per
  item; 3,000 items are about 1 MB of vectors). Binary quantisation was the first
  plan; int8 keeps the small model's quality at a size that doesn't matter.
  Indexing only queues an item for the copy; its vector is computed in batches
  when no sync is running, so a first import isn't slowed by a second model and
  the copy catches up once the index is current. An item enters the bundle with
  its vector. `offline.max_age_days` keeps only recent items in the copy.
- **Keyword search offline:** MiniSearch in the browser (prefix and small typos;
  all words must match). The time filter works offline too, with the same rules:
  items outside the range are dropped before scoring.
- **Semantic search offline:** the query is embedded on the phone with
  `paraphrase-multilingual-MiniLM-L12-v2` through transformers.js, the same ONNX
  file the server used for the stored vectors, so both sides produce the same
  vectors. Findling serves the model files (about 235 MB, downloaded once) and the
  ONNX WebAssembly runtime itself; no third-party host is involved. There is no
  switch: the installed app fetches the model by itself unless the browser reports
  mobile data or data saver (it retries when the connection changes), and a browser
  tab fetches it only after "Download now" on the Kept offline page. Until the model
  is there, offline search matches keywords. Online search is always hybrid on the
  server and never needs this model. On the benchmark queries the offline search finds the right
  note first in 79% of cases, like the model does on the server.
- **Originals offline:** only on demand. "Keep offline" on a hit downloads the
  original through `/api/v1/items/<source>/<id>/original` (connectors that
  implement `original()`: Paperless, Nextcloud, Markdown) and stores the file in
  IndexedDB. Everything else opens via its link once online.
- **Sync:** `/api/v1/offline/bundle?since=<seq>&epoch=<id>` returns changes and
  deletions after a sequence number, in pages. The epoch changes when the server
  rebuilds its index or the bundle's item shape changes (`offline.FORMAT`, sent
  as `format`); a phone that sees a new epoch starts over. The app syncs once
  the page is idle after start, and every ten minutes. The in-memory search index
  over the copy is built only when it is needed (the first local search, or the
  device going offline), in small chunks, so a large copy never blocks start-up.
- **Fast start:** the service worker serves hashed build files
  (`/_app/immutable/`) from its cache without a round trip; pages go to the
  network first but fall back to the cached shell after 1.5 s. The server marks
  hashed files `immutable` for a year, revalidates everything else, and gzips the
  web app (not the API). The navigation uses the role remembered from the last
  visit, so the tabs don't change after load.
- **Surviving restarts and updates:** the copy and kept originals live in
  IndexedDB, the model in transformers.js's Cache Storage, the app shell and the
  ONNX runtime in the service worker's caches. An app update replaces only the old
  shell cache. The app asks for persistent storage, so the browser doesn't evict
  it under storage pressure. A cold start offline needs no server: search works
  from the copy, whatever the session's state; signing out erases all of it.
- **HTTPS:** a service worker needs a trusted certificate. A self-signed LAN
  certificate is not enough. Recommended: a Tailscale `*.ts.net` certificate,
  or a certificate from your own CA installed on the phone.

## Android app

`android/` is a thin Kotlin wrapper: one activity with a WebView, no business logic.
The web app stays the product; the wrapper only does what a web page can't.

- **Links:** navigations on the configured server's origin stay in the WebView.
  Every other `http(s)` link, `target=_blank` and `window.open` goes to
  `Intent(ACTION_VIEW)` with `CATEGORY_BROWSABLE` and no package, so Android picks
  the default browser or the app that claims the link, without a picker. `intent:`
  URLs (a connector's `android_package` + `app_url`) are parsed, stripped of
  component, selector and flags, and started; without that app the
  `browser_fallback_url` goes to the browser. `file:`, `content:`, `javascript:`,
  `data:` and `blob:` navigations are refused. The routing is pure Kotlin
  (`Links.kt`) with JVM unit tests.
- **Page ↔ app:** the page talks to the app through a `WebMessageListener` named
  `FindlingAndroid`, injected for the server's origin only
  (`web/src/lib/nativeApp.ts`). It carries two messages: `theme` (status bar colours
  follow the page's light/dark choice) and `open-file` (a file from the offline copy,
  base64; the app writes it to its cache and opens it through a `FileProvider`).
  There is no `addJavascriptInterface`.
- **Security:** no file or content access, mixed content never, TLS errors cancel
  the load, no backup of app data. Plain `http` is allowed for any host, with a
  warning when the address is set. System and user-installed CAs are trusted.
- **Identification:** the user agent carries `FindlingAndroid/<version>`.

## Privacy and security

- Every connector uses a **dedicated read-only account or token** where the
  service supports it.
- The index is a copy of private data. Each owner decides whether their instance
  faces the internet or only a VPN, so Findling is built to be internet-facing:
  every API path needs a signed-in user or an API token (default deny).
- Secret stores (password managers) have no connector and never will.
- **Accounts (settled):** users with Argon2id passwords; the first admin is
  created with a one-time code from the server log. Server-side sessions in an
  HttpOnly, SameSite=Strict cookie; optional TOTP two-factor codes (can be
  required for admins); scoped, revocable API tokens for scripts; brute-force
  backoff; CSRF header check; strict CSP and other security headers; forwarded
  headers only from configured proxies. Details: [SECURITY.md](../SECURITY.md).
- **Who sees which source (settled):** visibility is per source. Each source has
  an owner and is private (the owner only), shared with chosen users, or visible
  to everyone with an account. Admins manage every source but find only what is
  shared with them, like anyone else. One function
  (`findling.auth.access.SourceAccessPolicy.visible`) decides it, and
  `SearchQuery.visible` is a required field that every index backend applies to
  keyword and vector hits alike, so search, Ask and any future route can't skip
  it. The offline bundle carries only the visible sources; its epoch covers the
  user and that set, so a phone starts over when access is taken back, and the
  web app wipes the copy and kept originals when another account signs in on the
  device. Users who aren't admins add their own sources, but only of connector
  types marked `user_addable` (a mailbox at a fixed address), with
  `admin_only_settings` left at their defaults; any other type could point the
  server at hosts on its network. Owners share their sources; only admins hand
  one to another owner. There is no per-item access inside a source: share a source only with
  people who may see everything its token sees. Secrets stay encrypted with the
  server key; the operator of the server can read all data.
- Per-connector exclusions (paths, tags, entity domains) are part of the config.
- The offline bundle on a phone is as sensitive as the index. *Open:* encrypting
  it at rest with a key derived from a PIN.

## Stack and why

| Layer | Choice | Why |
|---|---|---|
| Server, connectors | Python 3.13, FastAPI, Pydantic, uv | Connectors are the community's entry point, and Python is what most self-hosters write API scripts in; most service clients exist for it; best text-extraction and in-process embedding libraries. Speed is not a reason against it: the index and the model do the heavy work |
| Web app / PWA | SvelteKit (static build), TypeScript | Small, fast bundles matter for an offline app on a phone; no Node server at runtime |
| Index | Meilisearch | Hybrid keyword + vector search with typo tolerance in one engine, simple to run |
| Models | Built-in ONNX by default, Ollama optional | Trying Findling must not require a GPU or a model server |

Considered and rejected: **TypeScript everywhere** (shared types, one
language, but weaker text extraction and embedding ecosystem), **Go or Rust**
(single binary and faster, but much harder for the community to write
connectors in).

## Deployment

One `compose.yaml`, `docker compose up -d`:

| Container | Default | Role |
|---|---|---|
| `findling` | yes | API, web app, connectors, built-in embedder. Multi-arch image (amd64, arm64), published to GHCR for each release tag (docs/RELEASING.md) |
| `meilisearch` | yes | The index, official image, data in `meili/` |
| `ollama` | profile `ollama` | Larger embedding models on a GPU, and the "Ask" model |
| `tika` | profile `tika` | Extra file types and OCR |

Meilisearch stays a separate container: bundling it would mean running two
services in one image and tracking its releases ourselves. A single-container
mode for tiny setups is possible later through the SQLite index backend.

## Extension points

The core only knows interfaces. Each one is a plugin type, registered through
Python entry points (`findling.connectors`, `findling.extractors`,
`findling.embedders`, `findling.index`, `findling.answerers`), so a third-party
package can add one without changing Findling itself.

| Interface | Built-in | Possible later |
|---|---|---|
| Connector | Paperless, Nextcloud, Gmail, … | Any service with an API |
| Extractor | PDF, Office, text, Markdown | EPUB, email (`.eml`), audio transcripts |
| Embedder | Built-in ONNX (CPU, optional CUDA), Ollama, OpenAI-compatible | Other runtimes |
| Index | Meilisearch | Typesense, SQLite + sqlite-vec for tiny setups |
| Answerer | Ollama chat | Any OpenAI-compatible chat server |
