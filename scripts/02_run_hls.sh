#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Tests may opt out of machine-local configuration. env.sh should preserve defaults.
if [[ "${RUNNER_SKIP_ENV:-0}" != 1 && -f "$REPO_ROOT/env.sh" ]]; then
  set -a
  source "$REPO_ROOT/env.sh"
  set +a
fi


exec python3 -B "$REPO_ROOT/scripts/run_hls.py" "$@"
