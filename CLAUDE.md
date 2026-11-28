# Recallo

Open-source, local-only search across a person's self-hosted services: connectors
read each service, text is embedded with a multilingual model through Ollama,
and Meilisearch serves hybrid (keyword + vector) search as you type. Every hit
deep-links to the original item. A PWA keeps an offline copy on the phone.

Read before working: [README.md](README.md) (user view),
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (design and open questions),
[docs/CONNECTORS.md](docs/CONNECTORS.md) (connector contract and plan),
[docs/ROADMAP.md](docs/ROADMAP.md) (what's next). The facts about *this*
installation (hosts, tokens, deploy route) are in the git-ignored
`CLAUDE.local.md`.

## Language

Write everything in English: code, comments, docs, commits, chat. Only
produce German when explicitly asked to translate. The test data is partly
German on purpose (cross-language search is a core feature).

## Rules that define the project

- **Read-only.** A connector never writes, moves or deletes anything in a
  source service. Any API call with a side effect is a bug.
- **No secret stores.** There is no connector for password managers, and none
  will be added. Never index Vaultwarden/Bitwarden.
- **Search path without an LLM.** `/api/search` may call the embedding model
  and the index, nothing else. Keep the p95 under 150 ms; measure, don't assume.
- **Local only.** No cloud API as a requirement. Docs never suggest exposing the
  server to the internet.
- **Every hit has a deep link** that opens the item itself.
- **The repo will be public.** No IPs, hostnames, domains, user names, tokens or
  real documents in tracked files. Those go into `*.local.*` files, which git
  ignores. Test fixtures are invented.

## Quality bar

Recallo is meant to be a great open-source project, not a homelab script.
Every change is held to that.

- **Best practice by default.** Typed code (mypy/pyright strict, TypeScript
  strict), tests with every feature, ruff/Biome clean, small focused modules,
  clear names, no dead code. When unsure, follow what well-run projects in the
  same stack do.
- **Architecture for extension.** The core never knows about a specific
  service. Connectors, text extractors, embedders, the index backend and the
  answer model all sit behind small interfaces and are registered as plugins
  (Python entry points). Adding one must not require touching the core. If a
  feature needs a core change, design the extension point first, then the
  feature.
- **Stable contracts.** The connector protocol, the REST API (OpenAPI,
  versioned under `/api/v1`) and the config schema are public contracts.
  Change them deliberately, with a migration note.
- **Easy to run for strangers.** `docker compose up` with a documented
  `.env.example` must work on a fresh machine. Config is validated at start,
  with error messages that say how to fix the problem.
- **Easy to contribute.** README, ARCHITECTURE, CONNECTORS and CONTRIBUTING stay
  accurate. A new connector has a template, a fake service for tests and a
  checklist, so a first-time contributor can add one in an afternoon.
- **Production-grade basics.** Structured logging, health and metrics
  endpoints, graceful failure per connector (one broken source never stops
  the others), retries with backoff, CI on every push, semantic versioning,
  a changelog, and security reporting via SECURITY.md.
- **Think ahead, build small.** Keep future features possible (more sources,
  other index backends, multi-user, a native app), but build only what the
  roadmap needs now. No speculative abstractions without a second real user.

## Conventions

- Python 3.12, uv, FastAPI, ruff, pytest. Web app: SvelteKit static build +
  TypeScript. One `compose.yaml`; `restart: unless-stopped`, explicit
  `container_name`.
- A new connector = one module in `app/recallo/connectors/`, a fake service in
  `tests/fakes/`, and a row in `docs/CONNECTORS.md`.
- Docs describe the current state, not a log. Fix them in the same commit as
  the code.
- Commit and push only when asked.

## Spending context wisely

The owner is on a metered plan. Answer inline, keep replies short, and spawn a
subagent only for real fan-out.
