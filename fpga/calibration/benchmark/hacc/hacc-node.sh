#!/usr/bin/env bash
set -eo pipefail

fail() { printf '%s\n' "$*" >&2; exit 1; }

root=$(cd -- "$(dirname -- "$0")" && pwd)
action=${1:?Expected inventory, run, trace or ila}
node=${2:?Expected experiment node}
shift 2
[[ "$(hostname -s)" == "$node" ]] || fail "Expected $node, got $(hostname -s)."

export XILINX_XRT="${HACC_XRT_ROOT:-/opt/xilinx/xrt}"
export PATH="$XILINX_XRT/bin:$PATH"
export LD_LIBRARY_PATH="$XILINX_XRT/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
xrt="$XILINX_XRT/bin/xrt-smi"
if [[ ! -x "$xrt" ]]; then xrt="$XILINX_XRT/bin/xbutil"; fi
[[ -x "$xrt" ]] || fail "XRT inventory utility not found in $XILINX_XRT/bin."
if [[ "$action" == inventory ]]; then
    hostname -f
    "$xrt" examine
    exit
fi

target=${1:?Expected target}
shift
case "$target" in
    u280-hbm-base) archive=hacc-memory-benchmark-u280-hbm.29hJpCc2.tar.gz ;;
    u280-hbm-ila) archive=hacc-memory-benchmark-u280-hbm-ila-ac.39pGcIbW.tar.gz ;;
    u280-ddr-base) archive=hacc-memory-benchmark-u280-ddr.c05n9rTo.tar.gz ;;
    u280-ddr-ila) archive=hacc-memory-benchmark-u280-ddr-ila-ac.NhH6UBOA.tar.gz ;;
    u55c-hbm-base) archive=hacc-memory-benchmark.GpiLzCNJ.tar.gz ;;
    u55c-hbm-ila) archive=hacc-memory-benchmark-u55c-ila-ac.xTLxY64w.tar.gz ;;
    *) fail "Unknown target: $target" ;;
esac
case "$target:$node" in
    u280-*:hacc-legacy-01|u55c-*:hacc-u55c-01) ;;
    *) fail "$target is incompatible with $node." ;;
esac

run="$root/runs/$target"
require_bdf() {
    [[ "$1" =~ ^[[:xdigit:]]{4}:[[:xdigit:]]{2}:[[:xdigit:]]{2}\.1$ ]] ||
        fail "Pass the full user-function PCI BDF shown by XRT."
}
lock_node() {
    exec 9>"$HOME/hacc-ramcal/.$node.lock"
    flock -n 9 || fail "Another benchmark is active on $node."
}
load_manifest() {
    read -r board shell uuid < <(python3 - manifest.json <<'PY'
import json
import sys

with open(sys.argv[1]) as stream:
    manifest = json.load(stream)
assert manifest["case"] == "memory_benchmark" and manifest["tool_release"] == "2022.2"
print(manifest["board"], manifest["platform_receipt_shell"],
      manifest["xclbin"]["interface_uuid"].replace("-", "").lower())
PY
    )
    [[ "$target" == "${board#xc}"-* ]] || fail "Unexpected board in manifest: $board."
}
detect_bdf() {
    local management user_bdf
    local matches=()
    for management in /sys/bus/pci/devices/*.0/interface_uuids; do
        [[ -r "$management" ]] || continue
        tr -d '-' < "$management" | grep -Fiwq "$uuid" || continue
        user_bdf=${management%/interface_uuids}
        user_bdf=${user_bdf%.*}.1
        [[ -d "$user_bdf" ]] && matches+=("${user_bdf##*/}")
    done
    [[ ${#matches[@]} == 1 ]] ||
        fail "Expected one $board with interface UUID $uuid on $node. Matches: ${matches[*]:-none}."
    printf '%s\n' "${matches[0]}"
}
check_card() {
    local bdf=$1 evidence=$2 mgmt
    require_bdf "$bdf"
    "$xrt" examine -d "$bdf" -r platform > "$evidence/platform-before.txt" 2>&1
    grep -Fiwq "$shell" "$evidence/platform-before.txt" ||
        fail "The shell on $bdf does not match $shell. See $evidence/platform-before.txt."
    mgmt="/sys/bus/pci/devices/${bdf%.*}.0/interface_uuids"
    cat "$mgmt" > "$evidence/interface-uuids.txt"
    tr -d '-' < "$evidence/interface-uuids.txt" | grep -Fiwq "$uuid" ||
        fail "The application interface UUID on $bdf does not match the manifest."
    printf 'Verified %s on %s (%s)\n' "$board" "$node" "$bdf"
}
record_runtime() {
    local bdf=$1 output=$2 report
    for report in platform memory; do
        if ! "$xrt" examine -d "$bdf" -r "$report" > "$output/$report-after.txt" 2>&1; then
            printf 'XRT %s report failed; see %s/%s-after.txt\n' "$report" "$output" "$report" >&2
        fi
    done
}
check_csv() {
    python3 - "$1" "$2" <<'PY'
import csv
import sys

with open(sys.argv[1], newline="") as stream:
    rows = list(csv.DictReader(stream))
expected = int(sys.argv[2])
if len(rows) != expected or any(row.get("status") != "pass" for row in rows):
    raise SystemExit(f"{sys.argv[1]}: expected {expected} passing rows, got {len(rows)} rows")
print(f"{sys.argv[1]}: {expected} passing rows")
PY
}

case "$action" in
    run)
        bdf=${1:-auto}
        booking=${2:-unspecified}
        if [[ "$bdf" != auto ]]; then require_bdf "$bdf"; fi
        lock_node
        mkdir -p "$root/runs"
        mkdir "$run"
        cd "$run"
        tar -xzf "$root/bundles/$archive"
        sha256sum -c SHA256SUMS | tee bundle-verification.log
        load_manifest
        "$xrt" examine > xrt-inventory.txt 2>&1
        if [[ "$bdf" == auto ]]; then bdf=$(detect_bdf); fi
        check_card "$bdf" .
        printf '%s\n' "$bdf" > bdf
        {
            date -u
            hostname -f
            uname -a
            printf 'Booking: %s\nBundle: %s\nBDF: %s\n' "$booking" "$archive" "$bdf"
            sha256sum "$root/bundles/$archive"
        } > node.txt
        python3 build.py 2>&1 | tee host-build.log
        env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" smoke 1 smoke.csv 2>&1 | tee smoke.log
        check_csv smoke.csv 7
        env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" sweep 3 sweep.csv 2>&1 | tee sweep.log
        check_csv sweep.csv 219
        record_runtime "$bdf" .
        printf '%s\n' "$run"
        ;;
    trace|ila)
        [[ "$target" == *-ila ]] || fail "An ILA bundle is required."
        label=${1:?Expected capture label}
        shift
        [[ "$label" =~ ^[[:alnum:]][[:alnum:]_-]*$ ]] || fail "Invalid capture label."
        cd "$run"
        check_csv sweep.csv 219
        capture="trace-$label"
        if [[ "$action" == trace ]]; then
            words=${1:-65536}
            [[ "$words" == 4096 || "$words" == 65536 ]] || fail "Use 4096 or 65536 words."
            lock_node
            bdf=$(cat bdf)
            load_manifest
            mkdir "$capture"
            "$xrt" examine > "$capture/xrt-inventory.txt" 2>&1
            check_card "$bdf" "$capture"
            printf '%s\n' "$$" > "$capture/host-session.pid"
            env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" \
                trace read4 "$words" 1 0 12345 "$capture/host.csv" 2>&1 | tee "$capture/host.log"
            check_csv "$capture/host.csv" 1
            record_runtime "$bdf" "$capture"
        else
            server=${1:?Expected hardware-server host:port}
            device=${2:?Expected Vivado device name}
            vivado=${3:-vivado}
            grep -q '^RAMCAL_TRACE_READY ' "$capture/host.log" || fail "Wait for RAMCAL_TRACE_READY."
            kill -0 "$(cat "$capture/host-session.pid")" || fail "The trace host session ended."
            "$vivado" -mode batch -nolog -nojournal -source ila/capture.tcl \
                -tclargs "$server" "$device" fpga_kernel.ltx "$capture/raw" \
                2>&1 | tee "$capture/vivado.log"
            for tap in a c; do
                python3 ila/probes.py decode "$tap" "$capture/raw/$tap.csv" "$capture/$tap.jsonl" \
                    --expect-reads 4 --expect-writes 0 2>&1 | tee "$capture/decode-$tap.log"
            done
        fi
        ;;
    *) fail "Unknown action: $action" ;;
esac
