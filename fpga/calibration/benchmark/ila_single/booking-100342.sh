#!/usr/bin/env bash
set -euo pipefail

account=lpelorosso
node=hacc-u55c-05
build=hacc-build-01

for machine in "$build" "$node"; do
    ssh -T -o ConnectTimeout=8 "$account@$machine.inf.ethz.ch" python3 - "$machine" <<'PY'
import os
from pathlib import Path
import signal
import sys
import time

machine = sys.argv[1]
booking = str(Path.home() / "hacc-ramcal/booking-100342")
ports = {"45342", "45343", "45344"}


def experiments():
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            args = proc.joinpath("cmdline").read_bytes().decode(errors="replace").split("\0")
        except (OSError, ProcessLookupError):
            continue
        names = {Path(arg).name for arg in args}
        if names.intersection({"xvc_pcie", "hw_server", "vivado"}):
            try:
                environment = proc.joinpath("environ").read_bytes().split(b"\0")
            except OSError:
                environment = ()
            if any(field.startswith(f"RAMCAL_BOOKING_RUN={booking}/".encode()) for field in environment):
                yield int(proc.name)
                continue
        if "host" in names and "trace" in args and any(arg.startswith(booking + "/") for arg in args):
            yield int(proc.name)
        elif names.intersection({"vivado", "tee"}) and any(arg.startswith(booking + "/") for arg in args):
            yield int(proc.name)
        elif "hw_server" in names and any(
            f"set auto-open-servers xilinx-xvc:127.0.0.1:{port}" in args for port in ports
        ) and any(f"tcp:127.0.0.1:{port}" in args for port in ("46342", "46344")):
            yield int(proc.name)
        elif machine == "hacc-u55c-05" and "xvc_pcie" in names and "/dev/xfpga/xvc_pub.u50177.0" in args and any(
            f"TCP:127.0.0.1:{port}" in args for port in ports
        ):
            yield int(proc.name)


for pid in set(experiments()):
    try:
        os.kill(pid, signal.SIGTERM)
        print(f"{machine}: sent TERM to {pid}", flush=True)
    except ProcessLookupError:
        pass

time.sleep(2)
remaining = sorted(set(experiments()))
if remaining:
    print(f"{machine}: still present after TERM: {remaining}", flush=True)
    if machine != "hacc-build-01":
        sys.exit("Stop: the reserved FPGA node still has a previous test process.")
PY
done

ssh -T -o ConnectTimeout=8 "$account@$node.inf.ethz.ch" bash -s <<'REMOTE'
set -euo pipefail
[[ "$(hostname -s)" == hacc-u55c-05 ]]
root="$HOME/hacc-ramcal/booking-100342"
cd "$root/bundle"
test -x ./host
read -r booking previous_node bdf < "$root/hacc-u55c-05-repeat-01/run.txt"
[[ "$booking:$previous_node" == 100342:hacc-u55c-05 ]]
[[ "$bdf" =~ ^[[:xdigit:]]{4}:[[:xdigit:]]{2}:[[:xdigit:]]{2}\.1$ ]]
out=$(mktemp -d "$root/hacc-u55c-05-repeat.XXXXXXXX")
printf 'Run: %s\n' "$out"
printf '%s %s %s\n' "$booking" "$previous_node" "$bdf" > "$out/run.txt"

viv=/tools/Xilinx/Vivado/2024.2/bin
xrt_root=/opt/xilinx/xrt
export LD_LIBRARY_PATH="$xrt_root/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
xrt="$xrt_root/bin/xrt-smi"
[[ -x "$xrt" ]] || xrt="$xrt_root/bin/xbutil"
"$xrt" examine -d "$bdf" -r platform > "$out/platform.txt"
grep -Fq xilinx_u55c_gen3x16_xdma_base_3 "$out/platform.txt"
uuid=$(python3 -c 'import json; print(json.load(open("manifest.json"))["xclbin"]["interface_uuid"].replace("-", ""))')
tr -d '-' < "/sys/bus/pci/devices/${bdf%.*}.0/interface_uuids" | grep -Fiwq "$uuid"

listeners=$(ss -H -ltn)
xvc_port=
hw_port=
for ((candidate=45344; candidate<=45364; ++candidate)); do
    server_candidate=$((candidate + 1000))
    if ! grep -Eq ":(${candidate}|${server_candidate})[[:space:]]" <<< "$listeners"; then
        xvc_port=$candidate
        hw_port=$server_candidate
        break
    fi
done
if [[ -z "$xvc_port" ]]; then
    echo 'No free XVC/hardware-server port pair on the FPGA node.' >&2
    exit 1
fi
printf 'Ports: XVC %s, hw_server %s\n' "$xvc_port" "$hw_port"
export RAMCAL_BOOKING_RUN="$out"
command -v setsid >/dev/null

children=()
cleanup() {
    local pid
    for pid in "${children[@]}"; do
        kill -TERM -- "-$pid" 2>/dev/null || true
    done
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

wait_marker() {
    local pid=$1 marker=$2 log=$3
    for _ in {1..60}; do
        if grep -Eq "$marker" "$log"; then return 0; fi
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
    done
    tail -n 25 "$log" >&2
    printf 'Missing marker %s. Log: %s\n' "$marker" "$log" >&2
    return 1
}

wait_listener() {
    local pid=$1 port=$2 log=$3
    for _ in {1..30}; do
        kill -0 "$pid" 2>/dev/null || break
        if [[ -n "$(ss -H -ltn "sport = :$port")" ]]; then return 0; fi
        sleep 1
    done
    tail -n 25 "$log" >&2
    printf 'No listener on port %s. Log: %s\n' "$port" "$log" >&2
    return 1
}

mkfifo "$out/go.fifo"
exec 9<>"$out/go.fifo"
setsid env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" \
    trace repeat 65536 4 0 12345 "$out/repeat.csv" <&9 > "$out/host.log" 2>&1 &
host_pid=$!
children+=("$host_pid")
wait_marker "$host_pid" '^RAMCAL_TRACE_READY ' "$out/host.log"
echo 'XRT host ready'

xvc_device=/dev/xfpga/xvc_pub.u50177.0
for _ in {1..10}; do
    [[ -c "$xvc_device" && -r "$xvc_device" && -w "$xvc_device" ]] && break
    sleep 1
done
[[ -c "$xvc_device" && -r "$xvc_device" && -w "$xvc_device" ]] || {
    ls -l /dev/xfpga/ >&2
    exit 1
}
setsid "$viv/xvc_pcie" -d "$xvc_device" -test false -s "TCP:127.0.0.1:$xvc_port" > "$out/xvc.log" 2>&1 &
xvc_pid=$!
children+=("$xvc_pid")
wait_listener "$xvc_pid" "$xvc_port" "$out/xvc.log"

setsid "$viv/hw_server" -p0 -s "tcp:127.0.0.1:$hw_port" \
    -e "set auto-open-servers xilinx-xvc:127.0.0.1:$xvc_port" \
    -e 'set always-open-jtag 1' > "$out/hw-server.log" 2>&1 &
hw_pid=$!
children+=("$hw_pid")
wait_listener "$hw_pid" "$hw_port" "$out/hw-server.log"

sed -E 's/2022\.2/2024.2/g; s/^set_property (CONTROL\.[^ ]+) ([^ ]+) (\$core)$/if {![string equal -nocase [get_property \1 \3] \2]} {set_property \1 \2 \3}/' \
    ila-single/capture.tcl > "$out/capture-2024.2.tcl"
setsid "$viv/vivado" -mode batch -nolog -nojournal -source "$out/capture-2024.2.tcl" \
    -tclargs "127.0.0.1:$hw_port" debug_bridge_0 "$PWD/fpga_kernel.ltx" "$out/ila" > "$out/vivado.log" 2>&1 &
vivado_pid=$!
children+=("$vivado_pid")
wait_marker "$vivado_pid" '^RAMCAL_SINGLE_ILA_ARMED[[:space:]]*$' "$out/vivado.log"
kill -0 "$vivado_pid"
echo 'ILA armed. Starting repeat.'
printf 'go\n' >&9

if ! wait "$host_pid"; then cat "$out/host.log"; exit 1; fi
if ! wait "$vivado_pid"; then tail -n 40 "$out/vivado.log"; exit 1; fi
cat "$out/host.log"
python3 ila-single/decode.py "$out/ila/single.csv" "$out/repeat.csv" | tee "$out/decoded.json"
REMOTE
