#!/bin/sh
# Everything CI checks, in the same order. Run before every commit (the pre-commit
# hook does it for you):
#
#   tools/check.sh           privacy guard over all tracked files, then lint, types, tests
#   tools/check.sh staged    privacy guard over the staged changes only (pre-commit)
#
# The web app is checked too once its dependencies are installed (cd web && npm ci).
#
# Tests that need a model download or a running Meilisearch are marked and skipped
# here; run them with `uv run pytest -m model` / `-m meili`.
set -eu
cd "$(git rev-parse --show-toplevel)"

step() { printf '\n== %s\n' "$1"; }

step "privacy guard"
tools/privacy-guard.sh "${1:-tree}"
step "ruff"
uv run --frozen ruff check .
uv run --frozen ruff format --check .
step "mypy"
uv run --frozen mypy
step "pytest"
uv run --frozen pytest -q
if [ -d web/node_modules ]; then
  step "web app"
  (cd web && npm run -s lint && npm run -s check && npm run -s test >/dev/null && npm run -s test:idb >/dev/null && npm run -s build >/dev/null)
fi
printf '\nall checks passed\n'
