#!/usr/bin/env bash
set -eo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
if [[ -f "$root/env.sh" ]]; then
    set -a
    source "$root/env.sh"
    set +a
fi
export PYTHONDONTWRITEBYTECODE=1
exec python3 "$root/scripts/build_fpga.py" "$@"
