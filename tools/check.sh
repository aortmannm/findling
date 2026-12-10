#!/bin/sh
# Everything CI checks, in the same order. The pre-push hook runs it for you; it is
# quiet on success and prints a step's output only when that step fails.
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

PATH="$HOME/.local/bin:$PATH" # uv's default install location

log=$(mktemp)
trap 'rm -f "$log"' EXIT

# Runs a command silently; on failure prints its output and stops.
run() {
  if ! "$@" >"$log" 2>&1; then
    printf '== FAILED: %s\n' "$*"
    tail -n 60 "$log"
    exit 1
  fi
}

run tools/privacy-guard.sh "${1:-tree}"
[ "${1:-}" = staged ] && exit 0
run uv run --frozen ruff check .
run uv run --frozen ruff format --check .
run uv run --frozen mypy
run uv run --frozen pytest -q --tb=short
if [ -d web/node_modules ]; then
  cd web
  for script in lint check test test:idb build; do run npm run -s "$script"; done
  cd ..
fi
echo "all checks passed"
