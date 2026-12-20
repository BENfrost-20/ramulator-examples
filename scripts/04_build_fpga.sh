#!/usr/bin/env bash
set -eo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

# Tests may opt out of machine-local configuration. env.sh should preserve defaults.
if [[ "${RUNNER_SKIP_ENV:-0}" != 1 && -f "$root/env.sh" ]]; then
  set -a
  source "$root/env.sh"
  set +a
fi


export PYTHONDONTWRITEBYTECODE=1
exec python3 "$root/scripts/build_fpga.py" "$@"
