#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Tests may opt out of machine-local configuration. env.sh should preserve defaults.
if [[ "${RUNNER_SKIP_ENV:-0}" != 1 && -f "$ROOT/env.sh" ]]; then
  set -a
  source "$ROOT/env.sh"
  set +a
fi


# Full prepared accelerator RTL with canonical memory calibration.
exec python3 -B "$ROOT/scripts/run_calibration.py" "$@"
