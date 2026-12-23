#!/usr/bin/env bash
# shared-demo.sh — see shared projects (Labs, a prototype) with example people.
#
# Runs three throwaway Agendas on this Mac: the group's shared one, Avery's
# and Blake's. Change a todo on the shared board and watch it change on the
# other two. Nothing touches your installed Agenda, its data or Tailscale; the
# example data is in ./data/shared-demo (gitignored) and is made afresh
# each time.
#
# Usage:
#   scripts/shared-demo.sh             # start, and open the three boards
#   scripts/shared-demo.sh --no-open   # don't open the browser
# Ctrl-C stops all three.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/mac/Agenda/vendor/python/bin/python3"
STAMP="$ROOT/mac/Agenda/vendor/.requirements.sha256"
want="$(shasum -a 256 "$ROOT/requirements.txt" | awk '{print $1}')"
if [[ ! -x "$PY" ]] || [[ "$(cat "$STAMP" 2>/dev/null)" != "$want" ]]; then
    echo "==> Setting up Agenda's pinned Python (one-time download, about a minute)…"
    "$ROOT/mac/Agenda/scripts/vendor-python.sh"
    echo "$want" > "$STAMP"
fi
PYTHONDONTWRITEBYTECODE=1 exec "$PY" "$ROOT/scripts/shared_demo.py" "$@"
