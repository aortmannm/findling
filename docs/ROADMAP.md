# Roadmap

## M0 – Skeleton
- [ ] `pyproject.toml` (uv), FastAPI app, `compose.yaml` with Meilisearch
- [ ] Connector SDK: protocol, config model, HTTP helpers, cursor store, entry-point loading
- [ ] Ingest: extract, chunk, hash
- [ ] Connector conformance test suite and `recallo connector new` scaffold
- [ ] Embedder client for Ollama `/api/embed` and OpenAI-compatible `/v1/embeddings`
- [x] Privacy guard: `tools/privacy-guard.sh` as pre-commit and pre-push hook
- [ ] `tools/check.sh`: privacy guard, ruff, types, tests (pre-commit and CI)

## M1 – First two connectors, fast search
- [ ] `paperless` connector (full sync + webhook + poll fallback)
- [ ] `nextcloud` connector (files via WebDAV, text extraction)
- [ ] `/api/search` hybrid; measure p95 latency (target < 150 ms end to end)
- [ ] Minimal web app: one box, grouped results, deep links
- [ ] Spike: compare `bge-m3` vs `multilingual-e5` on a set of real EN↔DE queries

## M2 – Everything else
- [ ] `keep`, `mealie`, `homeassistant`, `immich`, `dawarich`, `bambuddy`, `homepage`, `markdown`
- [ ] Setup page with discovery and token test
- [ ] Nightly reconcile for deletions

## M3 – Offline PWA
- [ ] Trusted HTTPS (Tailscale cert or own CA)
- [ ] Service worker + IndexedDB bundle with delta sync
- [ ] Offline keyword search, then offline semantic search with an in-browser model
- [ ] Pin documents for offline viewing

## M4 – Ask
- [ ] `/api/ask`: top hits → local LLM via Ollama → answer with cited links

## Before going public
- [ ] No homelab details in tracked files (privacy guard green)
- [ ] README screenshots from fake data
- [ ] CONTRIBUTING.md, SECURITY.md, CI
