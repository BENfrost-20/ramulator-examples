#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
config="$here/remotes.env"
args=("$@")
for ((i=0; i<$#; i++)); do
    if [[ ${args[$i]} == --remotes-env ]]; then
        config=${args[$((i+1))]:?Expected configuration path}
    fi
done
if [[ -f "$config" ]]; then
    set -a
    source "$config"
    set +a
fi
exec python3 "$here/hacc_run.py" "$@"
