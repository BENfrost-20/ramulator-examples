#!/usr/bin/env bash
# Run from an extracted, checksummed XRT A/C trace bundle.
set -euo pipefail

bdf=${1:?Usage: bash capture.sh USER_BDF MODE [OPERATIONS]}
mode=${2:?Expected benchmark mode}
operations=${3:-4}
[[ "$bdf" =~ ^[[:xdigit:]]{4}:[[:xdigit:]]{2}:[[:xdigit:]]{2}\.1$ ]]
[[ "$operations" =~ ^[1-9][0-9]?$ && "$operations" -le 32 ]]
case "$mode" in
    repeat|chase|stride|word-write|byte-write|mixed|read4) ;;
    *) printf 'Unknown benchmark mode: %s\n' "$mode" >&2; exit 2 ;;
esac
node=$(hostname -s)
bundle=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
cd "$bundle"
sha256sum -c SHA256SUMS
read -r shell uuid image_uuid < <(python3 - "$node" <<'PY'
import json
import sys

with open("manifest.json") as stream:
    manifest = json.load(stream)
boards = {"xcu55c": ("HBM[0]", {"hacc-u55c-01"}),
          "xcu250": ("DDR[0]", {"hacc-legacy-01", "hacc-legacy-02"}),
          "xcu280": ("DDR[0]", {"hacc-legacy-01", "hacc-legacy-02"})}
if manifest.get("board") not in boards or not manifest.get("xrt_profile_trace_ac"):
    raise SystemExit("Expected a supported XRT A/C trace bundle")
bank, nodes = boards[manifest["board"]]
if sys.argv[1] not in nodes or manifest.get("memory") != {"m_axi_0": bank}:
    raise SystemExit("The XRT trace bundle does not match the reserved HACC node or bank")
image = manifest["xclbin"]
print(manifest["platform_receipt_shell"],
      image["interface_uuid"].replace("-", "").lower(), image["xclbin_uuid"])
PY
)
export XILINX_XRT="${HACC_XRT_ROOT:-/opt/xilinx/xrt}"
export LD_LIBRARY_PATH="$XILINX_XRT/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
unset XRT_INI_PATH
xrt="$XILINX_XRT/bin/xrt-smi"
if [[ ! -x "$xrt" ]]; then xrt="$XILINX_XRT/bin/xbutil"; fi
[[ -x "$xrt" ]]
mkdir -p "$HOME/hacc-ramcal"
exec 9>"$HOME/hacc-ramcal/.$node.lock"
flock -n 9 || { printf 'Another benchmark holds the node lock.\n' >&2; exit 1; }
run=$(mktemp -d "$bundle/xrt-$mode.XXXXXXXX")
printf 'Capture directory: %s\n' "$run"
{
    date -u
    hostname -f
    printf 'Booking: %s\nBDF: %s\nXCLBIN UUID: %s\n' "${HACC_BOOKING:-unspecified}" "$bdf" "$image_uuid"
    sha256sum manifest.json fpga_kernel.xclbin
} > "$run/node.txt"
"$xrt" examine -d "$bdf" -r platform > "$run/platform-before.txt"
grep -Fiwq "$shell" "$run/platform-before.txt"
cat "/sys/bus/pci/devices/${bdf%.*}.0/interface_uuids" > "$run/interface-uuids.txt"
tr -d '-' < "$run/interface-uuids.txt" | grep -Fixq "$uuid"
python3 build.py 2>&1 | tee "$run/host-build.log"
cd "$run"
# Prevent the inventory tools from writing their own trace into the capture.
export XRT_INI_PATH="$bundle/xrt.ini"
printf 'go\n' | env -u XCL_EMULATION_MODE "$bundle/host" "$bundle/fpga_kernel.xclbin" \
    "$bdf" trace "$mode" 4096 "$operations" 1 12345 host.csv 2>&1 | tee host.log
unset XRT_INI_PATH
(cd "$run/.." && "$xrt" examine -d "$bdf" -r dynamic-regions) > device-after.txt
grep -Fiwq "$image_uuid" device-after.txt
shopt -s nullglob
traces=(device_trace*.csv)
[[ ${#traces[@]} == 1 && -s "${traces[0]}" ]] || {
    printf 'Expected one nonempty device trace. Inspect %s.\n' "$run" >&2
    exit 1
}
printf 'Captured %s/%s\n' "$run" "${traces[0]}"
