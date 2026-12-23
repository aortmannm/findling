# Roadmap

## M0 – Skeleton
- [x] `pyproject.toml` (uv), FastAPI app, Meilisearch client
- [x] Connector SDK: protocol, config model, HTTP helpers, cursor store, entry-point loading
- [x] Ingest: extract, chunk, hash
- [x] Connector conformance test suite and `findling connector new` scaffold
- [x] Embedder: built-in ONNX (default, CPU) plus Ollama and OpenAI-compatible clients
- [x] `compose.yaml` with profiles `ollama` and `tika`; multi-arch image build in CI
- [x] Privacy guard: `tools/privacy-guard.sh` as pre-commit and pre-push hook
- [x] `tools/check.sh`: privacy guard, ruff, types, tests (pre-commit: privacy guard; pre-push and CI: everything)

## M1 – First two connectors, fast search
- [x] `paperless` connector (full sync + webhook + poll fallback)
- [x] `nextcloud` connector (files via WebDAV, text extraction)
- [x] `/api/search` hybrid; measure p95 latency (target < 150 ms end to end): 60 ms, see [BENCHMARKS.md](BENCHMARKS.md)
- [x] Minimal web app: one box, grouped results, deep links
- [x] Spike: built-in `multilingual-e5-small` vs `bge-m3` (Ollama) on invented EN↔DE queries; decide the default: `paraphrase-multilingual-mpnet-base-v2`, see [BENCHMARKS.md](BENCHMARKS.md)

## M2 – Everything else
- [x] `mealie`, `homeassistant`, `immich`, `homepage`, `markdown`
- [x] Time-range filter: presets and custom days, undated items hidden unless switched on, in search, Ask and the offline copy; search state in the URL
- [x] `gmail` (Gmail API, own OAuth client) and `gmail_imap` (app password): all mail and attachments, resumable first sync
- [x] `imap`: any IMAP server on the generic read-only IMAP layer, with an optional webmail link (`link_template`)
- [x] Per-source visibility: owner plus private / shared with users / everyone, enforced in search, Ask, the offline copy and originals
- [x] Sharing on the Sources page; users add their own sources (connector types without a free URL, e.g. Gmail), sign-ins per user
- [ ] `dawarich`, `bambuddy` (need access to the real service or its API docs first)
- Not planned: Google Keep (no official API outside Google Workspace)
- [x] Setup page with discovery and token test
- [x] Nightly reconcile for deletions (a daily full sync per source removes what is gone)
- [x] Relevance: hide weak semantic matches (keyword hits stay; meaning-only hits need a similarity floor and are capped; see BENCHMARKS.md)

## M3 – Offline PWA
- [ ] Trusted HTTPS (Tailscale cert or own CA)
- [x] Service worker + IndexedDB bundle with delta sync
- [x] Offline keyword search, then offline semantic search with an in-browser model
- [x] Pin documents for offline viewing (Paperless, Nextcloud, Markdown)
- [x] Android app (WebView wrapper): result links open in the default browser or the service's own app, signed APK on each release

## M4 – Ask
- [x] `/api/ask`: top hits → local LLM via Ollama → answer with cited links

## Workspaces
- [x] One per application: job ad, CV version, emails, company notes and saved searches; search and Ask limited to it

## Before going public
- [x] Safe login for internet-facing instances: accounts, sessions, optional TOTP, scoped API tokens, brute-force backoff, CSRF, security headers
- [x] Local connectors: a `connectors/` folder loaded at start and on reload, `findling connector new --local|test|reload`, per-source on/off, contained load errors
- [x] First-start wizard: no login, password, or password + two-factor codes (Authy and other TOTP apps); the first visitor sets it up (a setup code from the log unless on a private network); later changes need an admin or a setup code
- [ ] Re-enable CI once the Actions billing/minutes issue is fixed (free once the repo is public): the `push` and `pull_request` triggers are back in `.github/workflows/ci.yml`; still needed: "Enable workflow" under Actions → CI on GitHub (the workflow is disabled there)
- [x] No homelab details in tracked files (privacy guard green)
- [x] README screenshots from fake data (`npm run screenshots`)
- [x] Code of Conduct, Dependabot, gitleaks in CI, base images pinned by digest, rate limits on search/Ask/webhooks
- [x] Strict SemVer with one version source and a tag-only release workflow to GHCR (docs/RELEASING.md)
- [ ] First release: tag `v0.1.0` (the owner decides when), allow GHCR publishing for the repo
- [x] CONTRIBUTING.md, SECURITY.md, CI (workflows written; GitHub Actions has not run them yet)
