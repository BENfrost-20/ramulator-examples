#!/usr/bin/env bash
set -euo pipefail

here=$(cd -- "$(dirname -- "$0")" && pwd)
downloads="$HOME/Downloads"
archive="$downloads/u55c-100342-cdc-timing.tar.gz"
tmp=$(mktemp "$downloads/.u55c-100342-cdc-timing.XXXXXXXX")
trap 'rm -f "$tmp"' EXIT

ssh -T -o ConnectTimeout=8 pelorosso@10.79.23.200 '
    set -e
    run="$HOME/ramcal-u55c-single-ila.M4KotqCL"
    hw="$run/src/.fpga/hacc-memory-benchmark-u55c-single-ila.5LM49CBb/hw"
    out=$(mktemp -d "$run/cdc-timing.XXXXXXXX")
    cat > "$out/qualify-cdc.tcl"
    cd "$out"
    printf "CDC timing work directory: %s\n" "$out" >&2
    rc=0
    /opt/Xilinx/Vivado/2022.2/bin/vivado -mode batch -nojournal -nolog         -source "$out/qualify-cdc.tcl" -tclargs "$hw" "$out"         > "$out/vivado.log" 2>&1 || rc=$?
    printf "%s\n" "$rc" > vivado-exit-code.txt
    grep "^RAMCAL_CDC_" vivado.log >&2 || true
    if [ "$rc" -ne 0 ]; then tail -n 25 vivado.log >&2; fi
    tar -czf - -C "$out" .
' < "$here/qualify-cdc.tcl" > "$tmp"

tar -tzf "$tmp" >/dev/null
mv "$tmp" "$archive"
printf 'Saved: %s\n' "$archive"
tar -xOf "$archive" ./vivado-exit-code.txt | grep -Fxq 0
