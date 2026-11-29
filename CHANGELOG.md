# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Connector SDK (`recallo.sdk`): `Connector` base class, `Item`/`Delete`/`Checkpoint`,
  read-only HTTP client with retries, backoff, rate limit and pagination helpers.
- `recallo connector new <name>` scaffold and the `ConnectorConformance` test suite.
- Ingest: text extraction (text, PDF, DOCX, optional Apache Tika), chunking with
  hashing, an embedding cache so unchanged text is never embedded twice.
- Embedders: built-in `paraphrase-multilingual-mpnet-base-v2` on the CPU (default, chosen
  by the EN↔DE benchmark in docs/BENCHMARKS.md), Ollama, and any
  OpenAI-compatible server.
- Meilisearch index with hybrid keyword and vector search.
- Sync engine and scheduler: incremental syncs per connector, backoff on failure, a
  daily full sync that removes deleted items.
- Connectors: Paperless-ngx (with workflow webhooks), Nextcloud (WebDAV), Mealie, Home
  Assistant, Immich, Homepage and a Markdown folder. `SnapshotConnector` makes a
  connector for a list-only API one method.
- Offline PWA: installable, the app shell works offline, an IndexedDB copy of every
  item syncs by delta bundles, and searches run in the browser when the server is out
  of reach: keyword (MiniSearch) and, once switched on, by meaning with a small
  multilingual model served by Recallo itself.
- "Keep offline": originals from Paperless, Nextcloud and Markdown folders are stored
  on the phone and open without a connection.
- "Ask": `/api/v1/ask` streams an answer from a local chat model (Ollama) that cites
  the items it used; the web app links each citation.
- Optional shared access token (`RECALLO_ACCESS_TOKEN`) for the whole API; the web app
  asks for it once. A warning at start when Recallo listens beyond localhost without one.
- Setup page (`/setup/`): find services on given hosts, test settings and tokens, copy
  the resulting `recallo.toml` section.
- Web app (SvelteKit, static): one search box, results grouped by source, source
  filter, deep links; served by the API at `/`.
- API: `/api/v1/search` (hybrid, p95 60 ms over 3,000 items), `/api/v1/hooks/<source>`,
  `/api/v1/health`, `/api/v1/status`. CLI: `serve`, `sync`, `config check`,
  `connector new`, `connector list`.
- `compose.yaml` with `ollama` and `tika` profiles, Dockerfile, CI.
