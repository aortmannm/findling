# Findling

Open-source, local-only search across a person's self-hosted services: connectors
read each service, text is embedded with a multilingual model (built in, or Ollama),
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
- **Self-hosted, internet-ready.** No cloud API as a requirement. Each owner
  decides whether their instance faces the internet or only a VPN, so design
  every feature as internet-facing: authenticated by default, HTTPS beyond
  localhost, no unauthenticated endpoint that leaks data, rate limits on
  sign-in. Docs show HTTPS-proxy and VPN setups as equal options.
- **Every hit has a deep link** that opens the item itself. The one exception is a
  source whose links come from an owner setting left empty (IMAP without a webmail
  `link_template`): its hits show without a link (`links_optional`).
## Nothing private ever leaves this machine

This is the hardest rule in the project. The repo will be public, and a
pushed secret stays in GitHub's caches and forks even after a force-push.

- **Never commit or push** IPs, hostnames, domains, real names, e-mail
  addresses, user ids, tokens, keys, `.env` files, indexed data, screenshots
  of real data, or text from the owner's documents. Not in code, tests,
  fixtures, docs, commit messages or issue/PR text.
- Owner-specific facts go into git-ignored files only: `CLAUDE.local.md`,
  `*.local.*`, `privacy.local.txt`, `data/`.
- Test data and examples are **invented**. Use documentation addresses
  (`192.0.2.x`, `example.com`) and made-up names.
- **The privacy guard enforces it.** `tools/privacy-guard.sh` runs as the
  pre-commit hook (staged changes) and the pre-push hook (every outgoing
  commit), with generic patterns plus the owner's own words from
  `privacy.local.txt`. Enable it in every clone: `git config core.hooksPath
  .githooks`. Never bypass it (`--no-verify` is forbidden). If it blocks
  something, remove the data; don't weaken the pattern. A legitimate example
  line may carry the marker `privacy:allow`.
- If private data was committed but not pushed, rewrite the local commit
  before pushing. If it was ever pushed, stop and tell the owner at once: the
  token must be rotated and the history cleaned.

## Quality bar

Findling is meant to be a great open-source project, not a homelab script.
Every change is held to that.

- **Best practice by default.** Typed code (mypy/pyright strict, TypeScript
  strict), test-driven (see Testing), ruff/Biome clean, small focused modules,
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

## Connectors must be easy to write

The community extending Findling with connectors is how it grows. The connector
developer experience is a core feature, not an afterthought; judge every core
change by whether it makes writing a connector easier or harder.

- **Small surface.** A simple connector is one class and about 50 lines: give a
  name, a config model, `full_sync()` and `changes()`. Everything else is
  optional.
- **The SDK does the hard parts**, so a connector author never re-implements
  them: HTTP client with auth, retries, rate limits and pagination helpers;
  cursor storage; text extraction from files; chunking and embedding;
  deletion detection via reconcile; logging and health reporting.
- **Declarative config.** The connector's config is a Pydantic model. The
  setup page, validation and docs are generated from it, so the author writes
  no UI.
- **Scaffold and conformance.** `findling connector new <name>` creates the
  module, a fake service, tests and a docs page. A shared conformance test
  suite checks every connector against the contract (stable ids, working deep
  links, read-only, incremental sync); passing it is the definition of done.
- **Two ways to ship.** In-tree under `app/findling/connectors/`, or as a
  separate pip package found via the `findling.connectors` entry point, so a
  connector doesn't have to wait for a release.
- **A reference connector** stays the best-documented code in the repo and is
  the template others copy.
- Keep the connector API stable and versioned. A breaking change needs a
  deprecation period and a migration note in `docs/CONNECTORS.md`.

## Testing

Test-driven where it pays off, not as ritual.

- **Write the test first** for behaviour that matters: connector parsing and
  change detection, chunking and hashing, the search and offline-sync
  contracts, config validation, every bug fix (a failing test that reproduces
  it, then the fix).
- **Test behaviour through public interfaces**, not implementation details. A
  refactor that keeps behaviour must not break tests.
- **One test per behaviour, at the right level.** Don't test the same thing as
  a unit test, again as an integration test and again in the browser. Pick the
  cheapest level that really proves it:
  - unit tests for pure logic
  - connector tests against a fake of the service (`tests/fakes/`), never the
    real one
  - a few end-to-end tests for the critical paths (index → search → deep link,
    offline search)
- **Don't test the trivial:** getters, dataclasses, framework glue, third-party
  libraries, or code that is only wiring. No tests written just to raise a
  coverage number.
- **Measure the claims that matter:** search latency and EN↔DE retrieval
  quality get a small benchmark with fixed invented queries, run before and
  after changes to the embedder, chunking or ranking.
- Tests are fast and offline by default. Anything needing a real model or GPU
  is marked and runs separately.

## Conventions

- Python 3.12, uv, FastAPI, ruff, pytest. Web app: SvelteKit static build +
  TypeScript. One `compose.yaml`; `restart: unless-stopped`, explicit
  `container_name`.
- A new connector = one module in `app/findling/connectors/`, a fake service in
  `tests/fakes/`, and a row in `docs/CONNECTORS.md`.
- Docs describe the current state, not a log. Fix them in the same commit as
  the code.

## Working mode: autonomous

The owner does not want to approve every small step. Sessions run in auto
mode, and you drive the work yourself:

- **Pick the next step from `docs/ROADMAP.md`**, do it, test it, and move on
  without asking. Report briefly what was done.
- **Commit and push on your own** once the checks pass (privacy guard, lint,
  types, tests). Small, coherent commits straight to `main`; no PR needed.
- **Use a branch + PR only for large or risky changes** (a new contract
  version, a data migration, a big refactor). Merge it yourself when CI is
  green; the PR is the record, not an approval gate.
- **Fix your own mistakes** (failing CI, a broken build) right away, without
  asking.
- **Ask the owner only for:**
  - making the repo public, publishing a release, or changing its license
  - anything inside the homelab services: creating accounts or tokens,
    changing their settings, new LXCs, opening fence windows
  - deleting or rewriting pushed history
  - product decisions the roadmap doesn't settle (a new big feature, dropping
    one)
  When you ask, ask once, with a recommendation, and keep working on
  something else meanwhile.

## Spending context wisely

The owner is on a metered plan. Answer inline, keep replies short, and spawn a
subagent only for real fan-out.
