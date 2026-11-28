#!/bin/sh
# Privacy guard: refuses commits and pushes that contain private data.
#
#   tools/privacy-guard.sh staged          check the staged changes (pre-commit)
#   tools/privacy-guard.sh range A..B      check every commit in a range (pre-push)
#   tools/privacy-guard.sh tree            check every tracked file as it is now (CI)
#
# Two layers:
#   1. Generic patterns: private IPv4 ranges, e-mail addresses, keys and tokens.
#   2. privacy.local.txt (git-ignored): one extended regex per line with the
#      owner's own words - real hostnames, domains, names, user ids. Lines
#      starting with # are comments.
# Allow a generic hit on one line by adding the marker  privacy:allow  to it
# (for a documented example that really needs a private address).
set -eu
cd "$(git rev-parse --show-toplevel)"

GENERIC='(^|[^0-9.])(10\.[0-9]{1,3}|172\.(1[6-9]|2[0-9]|3[01])|192\.168)\.[0-9]{1,3}\.[0-9]{1,3}([^0-9]|$)'
GENERIC="$GENERIC"'|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
GENERIC="$GENERIC"'|-----BEGIN [A-Z ]*PRIVATE KEY-----'
GENERIC="$GENERIC"'|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}'
GENERIC="$GENERIC"'|sk-[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}'

LOCAL=privacy.local.txt

added_lines() {
  case "$1" in
    staged) git diff --cached -U0 --no-color ;;
    range)  git log -p -U0 --no-color --format= "$2" ;;
    tree)   git grep -I -h -e '' -- . | sed 's/^/+/' ;;
  esac | grep '^+' | grep -v '^+++ ' | sed 's/^+//' || true
}

files() {
  case "$1" in
    staged) git diff --cached --name-only --diff-filter=AM ;;
    range)  git log --name-only --format= --diff-filter=AM "$2" ;;
    tree)   git ls-files ;;
  esac | sort -u
}

fail=0
lines=$(added_lines "$@")

hits=$(printf '%s\n' "$lines" | grep -E "$GENERIC" | grep -v 'privacy:allow' || true)
if [ -n "$hits" ]; then
  echo "privacy-guard: generic private data found:" >&2
  printf '%s\n' "$hits" | head -20 >&2
  fail=1
fi

if [ -f "$LOCAL" ]; then
  pat=$(grep -v '^[[:space:]]*#' "$LOCAL" | grep -v '^[[:space:]]*$' | paste -sd'|' -)
  if [ -n "$pat" ]; then
    hits=$(printf '%s\n' "$lines" | grep -iE "$pat" || true)
    if [ -n "$hits" ]; then
      echo "privacy-guard: owner-specific data found (privacy.local.txt):" >&2
      printf '%s\n' "$hits" | head -20 >&2
      fail=1
    fi
    fhits=$(files "$@" | grep -iE "$pat" || true)
    if [ -n "$fhits" ]; then
      echo "privacy-guard: owner-specific file names:" >&2
      printf '%s\n' "$fhits" >&2
      fail=1
    fi
  fi
else
  echo "privacy-guard: $LOCAL missing - only generic patterns checked" >&2
fi

bad=$(files "$@" | grep -E '(^|/)(\.env|CLAUDE\.local\.md|[^/]*\.local\.[^/]*|data/.*)$' || true)
if [ -n "$bad" ]; then
  echo "privacy-guard: files that must never be committed:" >&2
  printf '%s\n' "$bad" >&2
  fail=1
fi

[ "$fail" -eq 0 ] || { echo "privacy-guard: refused. Move the data to a *.local.* file or replace it with an invented example." >&2; exit 1; }
