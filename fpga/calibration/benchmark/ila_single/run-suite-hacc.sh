#!/usr/bin/env bash
# Automated single-ILA capture from an already verified unified HACC payload.
set -Eeuo pipefail
shopt -s nullglob
fail() { printf '%s\n' "$*" >&2; exit 1; }
work=$PWD
out=${1:?Expected output directory}
bdf=${2:?Expected selected BDF}
selected=${3:-repeat,chase,stride,word-write,byte-write,mixed,read4}
IFS=, read -r -a modes <<< "$selected"
for mode in "${modes[@]}"; do
    case "$mode" in repeat|chase|stride|word-write|byte-write|mixed|read4) ;; *) fail "Unknown case: $mode" ;; esac
done
mkdir -p "$out"
configuration=$(python3 - <<'CONFIG'
import csv, json
with open('manifest.json') as f:
    m = json.load(f)
protocol = m.get('capture_protocol')
if protocol not in (None, 'vio-arm-after-prefill; hold-readback-until-capture; vio-disarm'):
    raise SystemExit('Unknown capture protocol')
with open('ila-single/clock-periods.tsv') as f:
    periods = {r['tap']: float(r['period_ns']) for r in csv.DictReader(f, delimiter='\t')}
if not all(0 < periods[k] < 100 for k in ('A', 'C')):
    raise SystemExit('Invalid routed clock periods')
if m.get('memory') == {'m_axi_0': 'HBM[0]'}:
    if abs(periods['C'] - 20 / 9) > .01:
        raise SystemExit('Unexpected HBM controller period')
    periods['C'] = 20 / 9
print(int(bool(protocol)), periods['A'], periods['C'])
CONFIG
)
read -r rearm period_a period_c <<< "$configuration"
[[ -n "${period_c:-}" ]] || fail 'Invalid capture configuration.'
periods=(--period-ns "$period_a" "$period_c")
cp ila-single/marker-path.tsv ila-single/marker-min.rpt ila-single/marker-max.rpt ila-single/clock-periods.tsv "$out/"
xrt_root=${XILINX_XRT:-/opt/xilinx/xrt}
xrt="$xrt_root/bin/xrt-smi"
[[ -x "$xrt" ]] || xrt="$xrt_root/bin/xbutil"
viv=${HACC_VIVADO_BIN:-}
if [[ -z "$viv" ]]; then
    for release in 2024.2 2023.2 2022.2; do
        if [[ -x "/tools/Xilinx/Vivado/$release/bin/vivado" ]]; then
            viv="/tools/Xilinx/Vivado/$release/bin"; break
        fi
    done
fi
[[ -n "$viv" ]] || viv=$(dirname "$(command -v vivado)")
for executable in "$viv/vivado" "$viv/hw_server" "$viv/xvc_pcie"; do
    [[ -x "$executable" ]] || fail "Missing executable: $executable"
done
"$viv/vivado" -version > "$out/hardware-manager-version.txt"
hardware_release=$(sed -nE 's/.*[Vv]ivado v(202[234]\.2).*/\1/p' "$out/hardware-manager-version.txt" | head -n 1)
[[ -n "$hardware_release" ]] || fail 'Unsupported Hardware Manager release.'
cleanup() {
    local pid
    for pid in ${children[@]+"${children[@]}"}; do
        kill -TERM -- "-$pid" 2>/dev/null || true
    done
    for pid in ${children[@]+"${children[@]}"}; do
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
    setsid env -u XCL_EMULATION_MODE ${host_environment[@]+"${host_environment[@]}"} ./host fpga_kernel.xclbin "$bdf" \
        trace "$mode" "$words" "$ops" "$stride" 12345 "$capture_dir/$mode.csv" <&9 > "$capture_dir/host.log" 2>&1 &
    host_pid=$!
    children+=("$host_pid")
    wait_marker "$host_pid" '^RAMCAL_TRACE_READY ' "$capture_dir/host.log"
    echo 'XRT host ready.'
    "$xrt" examine -d "$bdf" -r platform > "$capture_dir/platform-loaded.txt" 2>&1 ||
        printf 'XRT platform report failed. See %s/platform-loaded.txt\n' "$capture_dir" >&2

    server=${HACC_HW_SERVER:-127.0.0.1:$hw_port}
    if [[ -z ${HACC_HW_SERVER:-} ]]; then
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

    fi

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
    setsid env ${host_environment[@]+"${host_environment[@]}"} "$viv/vivado" -mode batch -nolog -nojournal -source "$capture" \
        -tclargs "$server" "${HACC_HW_DEVICE:-debug_bridge_0}" "$PWD/fpga_kernel.ltx" "$capture_dir/ila" > "$capture_dir/vivado.log" 2>&1 &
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
    grep -Eq '^PASS ' "$capture_dir/host.log" || fail 'Host did not report PASS.'
    cleanup
    python3 ila-single/suite_trace.py "$capture_dir/ila/single.csv" "$capture_dir/$mode.csv" \
        "$mode" "${periods[@]}" > "$capture_dir/decoded.json" 2> "$capture_dir/decode.log"
)

failed=0
printf 'mode\texit_code\n' > "$out/capture-status.tsv"
for mode in "${modes[@]}"; do
    capture_dir="$out/$mode"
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
exit "$failed"
