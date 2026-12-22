#!/usr/bin/env bash
# browser-tests.sh — run every browser test in tests/browser/, one by one.
#
# Each test starts its own dev server on a free port with a throwaway board
# and drives it in headless Chrome. A new tests/browser/*.mjs is picked up
# without editing this file. Exits 1 if any of them fails.
#
# Usage:
#   scripts/browser-tests.sh [shots-dir]   # screenshots go in shots-dir/<test>/
#
# Needs Node 22 or later and Chrome (set CHROME if it isn't found).

set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
shots="${1:-}"
failed=()

shopt -s nullglob
tests=("$ROOT"/tests/browser/*.mjs)
if [[ ${#tests[@]} == 0 ]]; then
    echo "ERROR: no browser tests found in tests/browser/." >&2
    exit 1
fi

for test in "${tests[@]}"; do
    name="$(basename "$test" .mjs)"
    echo
    echo "==> Browser test: $name"
    if [[ -n "$shots" ]]; then
        node "$test" "$shots/$name" || failed+=("$name")
    else
        node "$test" || failed+=("$name")
    fi
done

echo
if [[ ${#failed[@]} -gt 0 ]]; then
    echo "FAILED: ${failed[*]}" >&2
    exit 1
fi
echo "All ${#tests[@]} browser tests passed."
