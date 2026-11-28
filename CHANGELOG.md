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
- API: `/api/v1/health`, `/api/v1/status`. CLI: `serve`, `sync`, `config check`,
  `connector new`, `connector list`.
- `compose.yaml` with `ollama` and `tika` profiles, Dockerfile, CI.
