#!/usr/bin/env bash
set -eo pipefail

if [[ $# != 3 ]]; then
    echo "Usage: bash ferrandi.sh ORIGINAL_DDR4_XCI U280_BOARD_REPOSITORY NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
repo=$(cd -- "$src/../../../.." && pwd -P)
xci=$(realpath -- "$1")
board_repo=$(realpath -- "$2")
out=$(realpath -m -- "$3")
rtl="$repo/fpga/hbm_reference/spaced_reads/ramulator"
libmap=${VCS_LIB_MAP:?Set VCS_LIB_MAP to libraries built with Vivado 2022.2}
libmap=$(realpath -- "$libmap")
if [[ ! -r "$libmap/synopsys_sim.setup" || ! -r "$libmap/vivado-release.txt" ||
      $(<"$libmap/vivado-release.txt") != 2022.2 ]]; then
    echo 'Expected a VCS library map built with Vivado 2022.2.' >&2
    exit 2
fi
expected_xci=$(awk '$1 == "xci_sha256" { print $2 }' "$src/../u280_ddr_controller/controller-reference.tsv")
printf '%s  %s\n' "$expected_xci" "$xci" | sha256sum --check --status

mkdir -- "$out"
cd -- "$out"
mkdir input
cp -- "$xci" input/bd_b35e_ddr4_mem00_0.xci
cp -- "$src/"{ddr_probe.sv,patch_example.py} .
sha256sum "$xci" "$rtl/"{fpga_kernel.sv,control.sv} ddr_probe.sv patch_example.py > inputs.sha256
source /opt/Xilinx/Vivado/2022.2/settings64.sh
if ! vivado -version | grep -E '^Vivado v2022[.]2[[:space:]]' >/dev/null; then
    echo 'Vivado 2022.2 required.' >&2
    exit 2
fi
export VCS_HOME=/opt/synopsys/vcs/X-2025.06-SP2
export PATH="$VCS_HOME/bin:$PATH"
export VCS_TARGET_ARCH=linux64

/usr/bin/time -o example.time -f '%e wall_seconds' \
    vivado -mode batch -source "$src/export_ip.tcl" -tclargs "$board_repo" > example.log 2>&1
example=$(find "$out/example" -name '*.xpr' -print -quit)
test -f "$example"
/usr/bin/time -o export.time -f '%e wall_seconds' \
    vivado -mode batch -source "$src/export_probe.tcl" -tclargs "$example" "$rtl" "$libmap" > export.log 2>&1
bash "$src/run_vcs.sh"
