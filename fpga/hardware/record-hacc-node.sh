#!/usr/bin/env bash
# Record the live HACC configuration without changing the node or its cards.
set -euo pipefail

node=${1:?Usage: bash record-hacc-node.sh NODE BOOKING}
booking=${2:?Expected HACC booking number}
account=${HACC_USER:?Set HACC_USER to your ETH account}
if [[ ! $node =~ ^hacc-[a-z0-9-]+$ || ! $booking =~ ^[0-9]+$ ||
      ! $account =~ ^[[:alnum:]_][[:alnum:]_-]*$ ]]; then
    echo 'Expected a HACC node, numeric booking and valid ETH account.' >&2
    exit 2
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
directory="$root/.fpga/hacc-node-inventory/booking-$booking"
mkdir -p "$directory"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
snapshot=$(mktemp "$directory/$node.$stamp.XXXXXXXX")
ssh -o ConnectTimeout=12 "$account@$node.inf.ethz.ch" bash -s -- "$node" "$booking" <<'REMOTE' | tee "$snapshot"
set -euo pipefail
shopt -s nullglob
node=$(hostname -s)
if [[ "$node" != "$1" ]]; then
    printf 'Expected node %s. Connected to %s.\n' "$1" "$node" >&2
    exit 2
fi
printf 'Node: %s\nBooking: %s\nUTC: %s\n' "$node" "$2" "$(date -u +%FT%TZ)"
printf '\n=== PCI devices and drivers ===\n'
lspci -Dnnk -d 10ee:

printf '\n=== Application interface UUIDs ===\n'
for pci in /sys/bus/pci/devices/*.0; do
    [[ $(cat "$pci/vendor" 2>/dev/null) == 0x10ee ]] || continue
    for file in "$pci/interface_uuids" "$pci"/*/interface_uuids; do
        [[ -r "$file" ]] || continue
        printf '%s\n' "$file"
        cat "$file"
    done
done

printf '\n=== XRT inventory ===\n'
xrt_root=/opt/xilinx/xrt
export LD_LIBRARY_PATH="$xrt_root/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
xrt="$xrt_root/bin/xrt-smi"
[[ -x $xrt ]] || xrt="$xrt_root/bin/xbutil"
if [[ ! -x $xrt ]]; then
    printf 'No XRT inventory tool at %s\n' "$xrt_root"
    exit 0
fi
"$xrt" examine 2>&1 || true
for pci in /sys/bus/pci/devices/*.1; do
    [[ $(readlink "$pci/driver" 2>/dev/null) == */xocl ]] || continue
    bdf=${pci##*/}
    printf '\n=== XRT platform %s ===\n' "$bdf"
    "$xrt" examine -d "$bdf" -r platform 2>&1 || true
done
REMOTE
printf '\nSaved %s\n' "$snapshot"
