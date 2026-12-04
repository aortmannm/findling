# Contributing to Findling

Thanks for helping. The most valuable contribution is a **connector** for a
service you run yourself; the SDK is built so that one takes an afternoon.

## Set up

```sh
git clone <your fork> && cd findling
uv sync                                  # Python 3.12 and every dev tool
git config core.hooksPath .githooks      # checks before each commit and push
(cd web && npm ci)                       # only if you touch the web app
tools/check.sh                           # what CI runs
```

Tests run offline and in seconds. Two groups are opt-in:
`uv run pytest -m meili` needs a Meilisearch (see `tests/integration/`), and
`uv run pytest -m model` downloads the embedding model.

## Write a connector

1. `uv run findling connector new <name>` creates the connector, a fake of the
   service, tests and a docs page. They pass from the start.
2. Read [docs/CONNECTORS.md](docs/CONNECTORS.md), then replace the example API
   with the real one in the connector and in the fake. If the service can only
   list everything, subclass `SnapshotConnector` and write one method.
3. Make the conformance tests green: `uv run pytest tests/connectors/test_<name>.py`.

Checklist before you open the PR:

- [ ] Only reads. Every request is `GET`/`HEAD`/`PROPFIND`/`REPORT`; a read-only
      `POST` goes through `http.post_readonly()` and is listed in the test's
      `readonly_posts`.
- [ ] Every item's `url` opens the item itself, and its `id` survives a rename.
- [ ] The fake holds **invented** data only, and the tests never need the real
      service or a network.
- [ ] The settings have descriptions (they become the setup page's form).
- [ ] `docs/connectors/<name>.md` says how to create a read-only token, and the
      table in `docs/CONNECTORS.md` has a row for it.
- [ ] `tools/check.sh` passes.

A connector can also live in its own package: register the class under the
`findling.connectors` entry point and it shows up like a built-in one.

## Everything else

- **Conduct:** this project follows the [Code of Conduct](CODE_OF_CONDUCT.md).

- **Read first:** [ARCHITECTURE](docs/ARCHITECTURE.md) and
  [ROADMAP](docs/ROADMAP.md). Larger changes start as an issue.
- **Rules that don't bend:** connectors never write to a service; no connector
  for password managers or other secret stores; the search path never calls an
  LLM (keep `/api/v1/search` p95 under 150 ms, see
  [BENCHMARKS](docs/BENCHMARKS.md)); nothing needs a cloud service.
- **Tests:** write the test first for behaviour that matters, at the cheapest
  level that proves it; test through public interfaces.
- **Style:** typed code (mypy strict, TypeScript strict), ruff and Biome clean,
  small modules, docs updated in the same commit.
- **Privacy:** never commit real hostnames, addresses, names, tokens or data,
  not even in tests. Use `example.com`, `192.0.2.x` and made-up names. The
  privacy guard in the hooks catches the common cases; don't bypass it.
- **Screenshots:** `cd web && npm run screenshots` rebuilds the app and writes
  the README pictures (desktop and phone, light and dark) from the invented data
  in `web/scripts/demo.ts`; no server or real data involved. Run it when the UI
  changes visibly, and before a release.
- **Contracts:** the connector SDK, the `/api/v1` API and the config format
  are public. Breaking changes need a deprecation period and a note in
  [CHANGELOG.md](CHANGELOG.md). Versions follow SemVer strictly; what counts as
  breaking, and how a release is made: [docs/RELEASING.md](docs/RELEASING.md).
- **Changelog:** every user-visible change adds a line under `[Unreleased]` in
  [CHANGELOG.md](CHANGELOG.md) in the same PR.
