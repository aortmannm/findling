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
