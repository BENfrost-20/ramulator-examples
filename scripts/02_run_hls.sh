#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$REPO_ROOT/env.sh" ]]; then
  # shellcheck disable=SC1091
  source "$REPO_ROOT/env.sh"
fi
exec python3 -B "$REPO_ROOT/scripts/run_hls.py" "$@"
