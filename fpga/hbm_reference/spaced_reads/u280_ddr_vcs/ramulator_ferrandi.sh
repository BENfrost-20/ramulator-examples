#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 1 ]]; then
    echo "Usage: bash ramulator_ferrandi.sh NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
src=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
repo=$(cd -- "$src/../../../.." && pwd -P)
probe="$src/../ramulator"
cfg="$repo/fpga/hbm_reference/evidence/alveo-ramulator21-ferrandi-20261127/profiles/ddr4-xci-matched-2400.yaml"
ram=${RAMULATOR2_DIR:-${RAMULATOR_PREFIX:-$HOME/thesis/toolchain-ramulator21-dca0351/ramulator-install}}
verilator=${FPGA_VERILATOR:-/opt/verilator/verilator-5.030/bin/verilator}
python3_exe=${PYTHON3:-$HOME/.local/share/uv/python/cpython-3.11.18-linux-x86_64-gnu/bin/python3.11}
library=$(PYTHONPATH="$repo" "$python3_exe" -B -m tools.ramulator --prefix "$ram")
libdir=$(dirname -- "$library")
export RAMULATOR2_LIBDIR="$libdir"
export LD_LIBRARY_PATH="$libdir${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
out=$(realpath -m -- "$1")
mkdir -- "$out"
cd -- "$out"
sha256sum "$probe/"{fpga_kernel.sv,control.sv,bench.cpp} "$cfg" "$library" > inputs.sha256
"$verilator" --version > verilator-version.txt

/usr/bin/time -o build.time -f '%e wall_seconds' \
    "$verilator" --cc --exe --build -j "${JOBS:-12}" --Mdir obj --top-module fpga_kernel -Wno-fatal \
    -MAKEFLAGS "CXX=g++-13 LINK=g++-13 PYTHON3=$python3_exe" \
    -CFLAGS "-std=c++20 -DFPGA_WITH_RAMULATOR -I$repo/fpga/host -I$probe -I$ram/include" \
    -LDFLAGS "-L$libdir -Wl,-rpath,$libdir -Wl,--no-as-needed -lramulator -Wl,--as-needed" \
    "$probe/fpga_kernel.sv" "$probe/control.sv" "$probe/bench.cpp" > build.log 2>&1
/usr/bin/time -o simulation.time -f '%e wall_seconds' obj/Vfpga_kernel "$cfg" 292 | tee simulation.log
test "$(wc -l < latencies.csv)" -eq 1001
grep -q '^PASS 1000 AXI reads with Ramulator' simulation.log
