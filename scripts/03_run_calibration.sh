#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$ROOT/env.sh" ]]; then
  set -a
  source "$ROOT/env.sh"
  set +a
fi
exec python3 -B "$ROOT/scripts/run_calibration.py" "$@"
