#!/usr/bin/env bash
# Stage the committed source snapshot, replay the matched U55C suite, and collect evidence.
set -euo pipefail

here=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(git -C "$here" rev-parse --show-toplevel)
downloads="$HOME/Downloads"
output=$(mktemp "$downloads/.u55c-read-split.XXXXXXXX")
trap 'rm -f "$output"' EXIT
revision=$(git -C "$repo" rev-parse HEAD)
short_revision=${revision:0:8}
archive="$downloads/u55c-bambu-ramulator-4-8-$short_revision-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"

git -C "$repo" archive --format=tar.gz "$revision" |
ssh -T -o ConnectTimeout=8 pelorosso@10.79.23.200 'bash -c '"'"'
set -euo pipefail
work=$(mktemp -d "$HOME/ramcal-u55c-read-split.XXXXXXXX")
printf "Ferrandi work directory: %s\n" "$work" >&2
mkdir "$work/src"
tar -xzf - -C "$work/src"
cd "$work/src"
campaign=validation/calibrated-sim-20261201
prefix=${RAMULATOR2_DIR:-"$HOME/thesis/toolchain-ramulator21-dca0351/ramulator-install"}
receipt=${FPGA_RAMULATOR_RECEIPT:-"$prefix/ramulator-receipt.json"}
verilator=${FPGA_VERILATOR:-/opt/verilator/verilator-5.030/bin/verilator}
export FPGA_VERILATOR_CXX=${FPGA_VERILATOR_CXX:-/usr/bin/g++-13}
test -x "$FPGA_VERILATOR_CXX" || { echo "Compiler unavailable: $FPGA_VERILATOR_CXX" >&2; exit 1; }
python3 -B "$campaign/run_campaign.py" --target u55c_hbm --read-forward-ns 40 \
    --prefix "$prefix" --receipt "$receipt" --verilator "$verilator" \
    --work "$work/build" --output "$work/runs" >&2
python3 -B "$campaign/report_u55c_split.py" "$work/runs" "$work/analysis" |
    tee "$work/summary.txt" >&2
mv "$work/summary.txt" "$work/analysis/summary.txt"
tar -czf - -C "$work" runs analysis
'"'"'' > "$output"

tar -tzf "$output" >/dev/null
mv "$output" "$archive"
printf 'Saved: %s\n' "$archive"
