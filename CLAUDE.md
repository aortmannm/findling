# Seekloft

(Called Findling until 0.2.3, Recallo before that; old names remain only as fallbacks.)

Open-source, local-only search across a person's self-hosted services: connectors
read each service, text is embedded with a multilingual model (built in, or Ollama),
and Meilisearch serves hybrid (keyword + vector) search as you type. Every hit
deep-links to the original item. A PWA keeps an offline copy on the phone.

Docs, read only the one your task needs: [README.md](README.md) (user view),
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (design),
[docs/CONNECTORS.md](docs/CONNECTORS.md) (connector contract, SDK, checklist),
[docs/ROADMAP.md](docs/ROADMAP.md) (what's next). Facts about *this*
installation (hosts, tokens, deploy route) are in the git-ignored `CLAUDE.local.md`.

## Language

Write everything in English: code, comments, docs, commits, chat. The test data
is partly German on purpose (cross-language search is a core feature).

## Rules that define the project

- **Read-only.** A connector never writes, moves or deletes anything in a source
  service. Any API call with a side effect is a bug.
- **No secret stores.** No connector for password managers (never index
  Vaultwarden/Bitwarden).
- **Search path without an LLM.** `/api/search` may call the embedding model and
  the index, nothing else. Keep p95 under 150 ms; measure, don't assume.
- **Self-hosted, internet-ready.** No cloud API as a requirement. Design every
  feature as internet-facing: authenticated by default, HTTPS beyond localhost,
  no unauthenticated endpoint that leaks data, rate limits on sign-in.
- **Every hit has a deep link**, except sources whose link comes from an empty
  owner setting (IMAP without `link_template`, `links_optional`).
- **Core never knows a specific service.** Connectors, extractors, embedders,
  index backend and answer model sit behind small interfaces registered as
  plugins (entry points). A simple connector is one class (~50 lines); the SDK
  does HTTP, retries, cursors, extraction, chunking, reconcile. Details in
  docs/CONNECTORS.md.
- **Stable contracts.** Connector protocol, REST API (`/api/v1`, OpenAPI) and
  config schema are public. Strict SemVer: every behaviour change adds a
  CHANGELOG entry with its SemVer impact.

## Nothing private ever leaves this machine

The repo is public; a pushed secret stays in caches and forks after a force-push.

- **Never commit or push** IPs, hostnames, domains, real names, e-mail addresses,
  user ids, tokens, keys, `.env` files, indexed data, screenshots of real data, or
  text from the owner's documents. Not in code, tests, docs, commits or PR text.
- Owner-specific facts only in git-ignored files: `CLAUDE.local.md`, `*.local.*`,
  `privacy.local.txt`, `data/`.
- Test and demo data are plainly **invented** (`192.0.2.x`, `example.com`,
  made-up names, placeholder amounts like 1.234).
- `tools/privacy-guard.sh` runs as pre-commit and pre-push hook
  (`git config core.hooksPath .githooks`). Never bypass it (`--no-verify` is
  forbidden). If it blocks something, remove the data. A legitimate example line
  may carry `privacy:allow`.
- Private data committed but not pushed: rewrite the local commit. Ever pushed:
  stop and tell the owner at once.

## Testing

- Write the test first for behaviour that matters (parsing, change detection,
  chunking, search/offline contracts, config validation) and for every bug fix.
- Test through public interfaces, one test per behaviour at the cheapest level
  that proves it: unit for pure logic, connectors against fakes in
  `tests/fakes/`, a few end-to-end tests for critical paths.
- Don't test the trivial or chase coverage. Tests are fast and offline; model
  and Meilisearch tests are marked and run separately.

## Conventions

- Python 3.13, uv, FastAPI, ruff, mypy strict, pytest. Web: SvelteKit static
  build, TypeScript strict, Biome.
- A new connector = one module in `app/seekloft/connectors/`, a fake in
  `tests/fakes/`, a row in `docs/CONNECTORS.md`.
- Docs describe the current state, not a log. Fix them in the same PR.

## Working mode

- **Every change goes through a PR** (main is protected; no direct push). Merge
  it yourself when CI is green and the owner asked for the change.
- **Cards on the owner's task board are pre-approved**, dependency updates
  included: merge on green CI, then deploy (steps in the local notes). If
  production isn't reachable, block the card as "merged, waiting for deploy".
- Fix your own mistakes (failing CI, broken build) right away.
- **Ask the owner only for:** releases, visibility or license changes; anything
  inside the homelab (accounts, tokens, settings, LXCs, fence windows);
  rewriting pushed history; product decisions the roadmap doesn't settle. Ask
  once, with a recommendation.

## Spending tokens wisely

The owner is on a metered plan and hits limits fast.

- Read only the files the task touches; use `grep`/`rg` and line ranges instead
  of whole files. Don't open `docs/images/` or other binaries unless asked.
- While fixing, re-run only the failing tests (`uv run pytest -q path::test`,
  `node --test file`). Run the full `tools/check.sh` once before the PR.
- Keep command output short: `-q`, `--tb=short`, `| tail -n 40`. Never dump
  full logs, `docker logs` without `--tail`, or build output.
- Answer briefly, no recap of what you just did. Spawn a subagent only for
  real fan-out.
