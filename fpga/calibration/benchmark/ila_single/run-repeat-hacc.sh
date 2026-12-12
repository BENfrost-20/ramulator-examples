#!/usr/bin/env bash
# Capture native timestamps on the reserved HACC node.
set -Eeuo pipefail
trap 'status=$?; printf "Launcher error at line %s (exit %s)\\n" "$LINENO" "$status" >&2' ERR
shopt -s nullglob

fail() { printf '%s\n' "$*" >&2; exit 1; }
booking=${1:?Usage: bash RUNNER BOOKING NODE BUNDLE [MODE]}
node=${2:?Expected reserved node}
archive=$(realpath -- "${3:?Expected the timestamp bundle}")
[[ "$booking" =~ ^[0-9]+$ && "$node" =~ ^hacc-(u55c|legacy)-[0-9]{2}$ ]] || fail 'Invalid booking or node.'
[[ "$(hostname -s)" == "$node" ]] || fail "Run on the reserved node $node."
[[ -s "$archive" ]] || fail "Missing archive: $archive"

root="$HOME/hacc-ramcal/booking-$booking"
mkdir -p "$root"
work=$(mktemp -d "$root/ila-timestamps.XXXXXXXX")
out="$work/results"
mkdir "$out" "$work/bundle"
printf 'Run directory: %s\n' "$work"
tar -xzf "$archive" -C "$work/bundle"
cd "$work/bundle"
sha256sum -c SHA256SUMS > "$out/bundle-verification.txt"
sha256sum "$archive" > "$out/bundle-sha256.txt"
cp manifest.json ila-single/marker-path.tsv ila-single/marker-{min,max}.rpt "$out/"

read -r board shell uuid suite rearm < <(python3 - manifest.json <<'PY'
import json
import sys

with open(sys.argv[1]) as stream:
    m = json.load(stream)
supported = {
    ("xcu55c", "u55c-hbm-single-timestamps"): "HBM[0]",
    ("xcu280", "u280-hbm-single-timestamps"): "HBM[0]",
    ("xcu280", "u280-ddr-single-timestamps"): "DDR[0]",
    ("xcu250", "u250-ddr-single-timestamps"): "DDR[0]",
}
suite = m["ila_variant"].endswith("-single-suite")
variant = m["ila_variant"]
if suite:
    variant = variant[:-len("-suite")] + "-timestamps"
bank = supported.get((m["board"], variant))
if not bank or m["tool_release"] != "2022.2" or m["memory"] != {"m_axi_0": bank}:
    raise SystemExit("Unexpected bundle variant")
protocol = m.get("capture_protocol")
rearm = protocol == "vio-arm-after-prefill; hold-readback-until-capture; vio-disarm"
if protocol and not rearm:
    raise SystemExit("Unknown capture protocol")
if rearm and (not suite or bank != "DDR[0]" or m["board"] not in ("xcu250", "xcu280")):
    raise SystemExit("Rearm capture requires a supported DDR suite")
print(m["board"], m["platform_receipt_shell"], m["xclbin"]["interface_uuid"].replace("-", "").lower(), int(suite), int(rearm))
PY
)
case "$board:$node" in
    xcu55c:hacc-u55c-*|xcu280:hacc-legacy-*|xcu250:hacc-legacy-*) ;;
    *) fail "Board $board is incompatible with node $node." ;;
esac
modes=(repeat)
if [[ "$suite" == 1 ]]; then
    modes=(repeat chase stride word-write byte-write mixed read4)
    if [[ -n ${4:-} ]]; then
        case "$4" in
            repeat|chase|stride|word-write|byte-write|mixed|read4) modes=("$4") ;;
            *) fail "Unknown benchmark mode: $4" ;;
        esac
    fi
elif (( $# > 3 )); then
    fail 'The repeat-only bundle does not accept a benchmark mode.'
fi
periods=()
if [[ -f ila-single/clock-periods.tsv ]]; then
    cp ila-single/clock-periods.tsv "$out/"
    read -r period_a period_c < <(python3 - manifest.json ila-single/clock-periods.tsv <<'PY'
import csv
import json
import sys

with open(sys.argv[1]) as stream:
    m = json.load(stream)
with open(sys.argv[2]) as stream:
    periods = {line["tap"]: float(line["period_ns"]) for line in csv.DictReader(stream, delimiter="\t")}
hbm = m["memory"]["m_axi_0"] == "HBM[0]"
expected_c = 20 / 9 if hbm else 10 / 3
if abs(periods["A"] - 10) > .01 or abs(periods["C"] - expected_c) > .01:
    raise SystemExit("Unexpected routed tap periods")
print(periods["A"], expected_c if hbm else periods["C"])
PY
    )
    periods=(--period-ns "$period_a" "$period_c")
elif [[ "$board" != xcu55c || "$suite" == 1 ]]; then
    fail 'Missing routed tap clock periods.'
fi
cards=()
for management in /sys/bus/pci/devices/*.0/interface_uuids; do
    [[ -r "$management" ]] || continue
    tr -d '-' < "$management" | grep -Fiwq "$uuid" || continue
    user_pci=${management%/interface_uuids}
    user_pci=${user_pci%.*}.1
    [[ -d "$user_pci" ]] && cards+=("${user_pci##*/}")
done
[[ ${#cards[@]} == 1 ]] || fail "Expected exactly one matching $board. Found: ${cards[*]:-none}"
bdf=${cards[0]}
printf '%s %s %s\n' "$booking" "$node" "$bdf" > "$out/run.txt"
date -Iseconds > "$out/started-at.txt"

xrt_root=${XILINX_XRT:-/opt/xilinx/xrt}
export LD_LIBRARY_PATH="$xrt_root/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
xrt="$xrt_root/bin/xrt-smi"
[[ -x "$xrt" ]] || xrt="$xrt_root/bin/xbutil"
viv=${HACC_VIVADO_BIN:-}
if [[ -z "$viv" ]]; then
    for release in 2024.2 2023.2; do
        if [[ -x "/tools/Xilinx/Vivado/$release/bin/vivado" ]]; then
            viv="/tools/Xilinx/Vivado/$release/bin"
            break
        fi
    done
fi
for executable in "$xrt" "$viv/vivado" "$viv/hw_server" "$viv/xvc_pcie"; do
    [[ -x "$executable" ]] || fail "Missing executable: $executable"
done
"$viv/vivado" -version > "$out/hardware-manager-version.txt"
hardware_release=$(sed -nE 's/.*[Vv]ivado v(202[34]\.2).*/\1/p' "$out/hardware-manager-version.txt" | head -n 1)
[[ "$hardware_release" == 2023.2 || "$hardware_release" == 2024.2 ]] || {
    cat "$out/hardware-manager-version.txt" >&2
    fail 'Expected Vivado Hardware Manager 2023.2 or 2024.2.'
}
"$xrt" examine -d "$bdf" -r platform > "$out/platform-before.txt"
grep -Fiwq "$shell" "$out/platform-before.txt" || fail "Unexpected shell on $bdf."
python3 build.py --xrt-root "$xrt_root" 2>&1 | tee "$out/host-build.log"

cleanup() {
    local pid
    for pid in "${children[@]}"; do
        kill -TERM -- "-$pid" 2>/dev/null || true
    done
    for pid in "${children[@]}"; do
        wait "$pid" 2>/dev/null || true
    done
    children=()
}

wait_marker() {
    local pid=$1 marker=$2 log=$3
    for _ in {1..60}; do
        if grep -Eq "$marker" "$log"; then return 0; fi
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
    done
    tail -n 25 "$log" >&2
    fail "Missing marker $marker in $log"
}
wait_listener() {
    local pid=$1 port=$2 log=$3
    for _ in {1..30}; do
        if [[ -n "$(ss -H -ltn "sport = :$port")" ]]; then return 0; fi
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
    done
    tail -n 25 "$log" >&2
    fail "Port $port is not listening."
}

run_capture() (
    set -Eeuo pipefail
    mode=$1
    capture_dir=$2
    mkdir -p "$capture_dir"
    words=4096
    ops=4
    stride=1
    case "$mode" in
        repeat) words=65536; stride=0 ;;
        read4) ops=1 ;;
    esac
    listeners=$(ss -H -ltn)
    xvc_port=
    for ((candidate=45344; candidate<=45364; ++candidate)); do
        server_candidate=$((candidate + 1000))
        if ! grep -Eq ":($candidate|$server_candidate)[[:space:]]" <<< "$listeners"; then
            xvc_port=$candidate
            hw_port=$server_candidate
            break
        fi
    done
    [[ -n "$xvc_port" ]] || fail 'No free XVC and hw_server port pair.'
    children=()
    trap cleanup EXIT
    trap 'exit 130' INT TERM HUP

    mkfifo "$work/$mode.go"
    exec 9<>"$work/$mode.go"
    rm "$work/$mode.go"
    host_environment=()
    if [[ "$rearm" == 1 ]]; then
        host_environment=(RAMCAL_TRACE_HOLD_READBACK=1 RAMCAL_REARM_REQUIRED=1)
    fi
    setsid env -u XCL_EMULATION_MODE "${host_environment[@]}" ./host fpga_kernel.xclbin "$bdf" \
        trace "$mode" "$words" "$ops" "$stride" 12345 "$capture_dir/$mode.csv" <&9 > "$capture_dir/host.log" 2>&1 &
    host_pid=$!
    children+=("$host_pid")
    wait_marker "$host_pid" '^RAMCAL_TRACE_READY ' "$capture_dir/host.log"
    echo 'XRT host ready.'
    "$xrt" examine -d "$bdf" -r platform > "$capture_dir/platform-loaded.txt" 2>&1 ||
        printf 'XRT platform report failed. See %s/platform-loaded.txt\n' "$capture_dir" >&2

    xvc_device=${HACC_XVC_DEVICE:-}
    if [[ -z "$xvc_device" && "$rearm" == 1 ]]; then
        IFS=: read -r domain bus slot_function <<< "$bdf"
        slot=${slot_function%.*}
        pci_function=${slot_function##*.}
        device_id=$((16#$domain * 65536 + 16#$bus * 256 + 16#$slot * 8 + 16#$pci_function))
        xvc_device="/dev/xfpga/xvc_pub.u${device_id}.0"
    fi
    if [[ -n "$xvc_device" ]]; then
        for _ in {1..10}; do
            [[ -c "$xvc_device" && -r "$xvc_device" && -w "$xvc_device" ]] && break
            sleep 1
        done
    fi
    if [[ -z "$xvc_device" ]]; then
        for _ in {1..10}; do
            devices=()
            for device in /dev/xfpga/xvc_pub.*; do
                [[ -c "$device" && -r "$device" && -w "$device" ]] && devices+=("$device")
            done
            if (( ${#devices[@]} != 0 )); then break; fi
            sleep 1
        done
        [[ ${#devices[@]} == 1 ]] ||
            fail "Set HACC_XVC_DEVICE to the endpoint for $bdf. Accessible devices: ${devices[*]:-none}"
        xvc_device=${devices[0]}
    fi
    [[ "$xvc_device" == /dev/xfpga/xvc_pub.* && -c "$xvc_device" && -r "$xvc_device" && -w "$xvc_device" ]] ||
        fail "XVC device is inaccessible: $xvc_device"
    printf '%s\n' "$xvc_device" > "$capture_dir/xvc-device.txt"
    setsid "$viv/xvc_pcie" -d "$xvc_device" -test false -s "TCP:127.0.0.1:$xvc_port" > "$capture_dir/xvc.log" 2>&1 &
    children+=("$!")
    wait_listener "$!" "$xvc_port" "$capture_dir/xvc.log"
    setsid "$viv/hw_server" -p0 -s "tcp:127.0.0.1:$hw_port" \
        -e "set auto-open-servers xilinx-xvc:127.0.0.1:$xvc_port" \
        -e 'set always-open-jtag 1' > "$capture_dir/hw-server.log" 2>&1 &
    children+=("$!")
    wait_listener "$!" "$hw_port" "$capture_dir/hw-server.log"

    # Keep the verified build bundle intact. Run the capture copy with the
    # installed Hardware Manager and export both formats from one upload.
    capture="$capture_dir/capture-$hardware_release.tcl"
    capture_source=${HACC_CAPTURE_TCL:-ila-single/capture.tcl}
    [[ -r "$capture_source" ]] || fail "Missing capture source: $capture_source"
    sha256sum "$capture_source" > "$capture_dir/capture-source.sha256"
    sed -E "s/2022\.2/$hardware_release/g" "$capture_source" |
        sed -E 's/^set_property (CONTROL\.[^ ]+) ([^ ]+) (\$core)$/if {![string equal -nocase [get_property \1 \3] \2]} {set_property \1 \2 \3}/' \
        > "$capture"
    if ! grep -Fq -- '-vcd_file' "$capture"; then
        sed -i '/^write_hw_ila_data -csv_file/a write_hw_ila_data -vcd_file [file join $output single.vcd] $data' "$capture"
    fi
    setsid env "${host_environment[@]}" "$viv/vivado" -mode batch -nolog -nojournal -source "$capture" \
        -tclargs "127.0.0.1:$hw_port" "${HACC_HW_DEVICE:-debug_bridge_0}" "$PWD/fpga_kernel.ltx" "$capture_dir/ila" > "$capture_dir/vivado.log" 2>&1 &
    vivado_pid=$!
    children+=("$vivado_pid")
    wait_marker "$vivado_pid" '^RAMCAL_SINGLE_ILA_ARMED[[:space:]]*$' "$capture_dir/vivado.log"
    kill -0 "$vivado_pid"
    printf 'go\n' >&9
    if [[ "$rearm" == 1 ]]; then
        wait_marker "$host_pid" '^RAMCAL_TRACE_DRAINED ' "$capture_dir/host.log"
        if ! wait "$vivado_pid"; then tail -n 40 "$capture_dir/vivado.log"; exit 1; fi
        printf 'collect\n' >&9
        if ! wait "$host_pid"; then cat "$capture_dir/host.log"; exit 1; fi
    else
        if ! wait "$host_pid"; then cat "$capture_dir/host.log"; exit 1; fi
        if ! wait "$vivado_pid"; then tail -n 40 "$capture_dir/vivado.log"; exit 1; fi
    fi
    cat "$capture_dir/host.log"
    [[ -s "$capture_dir/ila/single.csv" && -s "$capture_dir/ila/single.vcd" ]] || fail 'Missing CSV or VCD capture.'
    cleanup
    if [[ "$suite" == 1 ]]; then
        python3 ila-single/suite_trace.py "$capture_dir/ila/single.csv" "$capture_dir/$mode.csv" \
            "$mode" "${periods[@]}" > "$capture_dir/decoded.json" 2> "$capture_dir/decode.log"
    else
        python3 ila-single/timestamp_decode.py "$capture_dir/ila/single.csv" "$capture_dir/$mode.csv" \
            "${periods[@]}" > "$capture_dir/decoded.json" 2> "$capture_dir/decode.log"
        cat "$capture_dir/decoded.json"
    fi
)

failed=0
printf 'mode\texit_code\n' > "$out/capture-status.tsv"
for mode in "${modes[@]}"; do
    capture_dir="$out"
    if [[ "$suite" == 1 ]]; then capture_dir="$out/$mode"; fi
    echo "Capturing $mode in $capture_dir"
    set +e
    run_capture "$mode" "$capture_dir"
    status=$?
    set -e
    printf '%s\t%s\n' "$mode" "$status" >> "$out/capture-status.tsv"
    if (( status != 0 )); then
        if [[ -s "$capture_dir/decode.log" ]]; then cat "$capture_dir/decode.log" >&2; fi
        printf 'Capture or validation failed for %s (exit %s)\n' "$mode" "$status" >&2
        failed=1
    fi
done
tar -czf "$work/results.tar.gz" -C "$out" .
printf 'HACC results: %s/results.tar.gz\n' "$work"
exit "$failed"
