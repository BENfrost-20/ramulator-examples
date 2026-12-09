#!/usr/bin/env bash
# Run one or more Alveo single-ILA builds in a fresh Ferrandi campaign.
set -euo pipefail
trap 'exit 130' INT TERM HUP
stage=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
base=${RAMCAL_BASE_SOURCE:-"$HOME/ramcal-u55c-timestamps.F34UlVyz/src"}
if [[ -z ${RAMCAL_BASE_SOURCE:-} && ! -r "$base/fpga/run.py" ]]; then
    base="$HOME/ramcal-u55c-single-ila.M4KotqCL/src"
fi
targets=("$@")
suite=${RAMCAL_ILA_SUITE:-0}
if (( ${#targets[@]} == 0 )); then
    targets=(u280-hbm u280-ddr u250-ddr)
    if [[ "$suite" == 1 ]]; then targets=(u55c "${targets[@]}"); fi
fi
for target in "${targets[@]}"; do
    case "$target" in
        u55c|u280-hbm|u280-ddr|u250-ddr) ;;
        *) printf 'Unsupported target: %s\n' "$target" >&2; exit 2 ;;
    esac
done
[[ -r "$base/fpga/run.py" ]] || { echo "Missing source tree: $base" >&2; exit 1; }
source="$stage/src"
mkdir "$source"
tar -C "$base" --exclude=.fpga --exclude=.git -cf - . | tar -C "$source" -xf -
cp -R "$stage/overlay/." "$source/"
if [[ -z ${FPGA_BUILD_ENV:-} && -r "$source/fpga/build.env.sh" ]]; then
    export FPGA_BUILD_ENV="$source/fpga/build.env.sh"
fi
if [[ "$suite" == 1 ]]; then
    echo "Validating the suite sampler with Vivado 2022.2 XPM simulation."
    mkdir "$stage/xsim"
    (
        set +u
        source "${FPGA_VIVADO_SETTINGS:-/opt/Xilinx/Vivado/2022.2/settings64.sh}"
        set -u
        cd "$stage/xsim"
        vivado -version > vivado-version.txt
        grep -Fq 'Vivado v2022.2 ' vivado-version.txt
        xpm="$XILINX_VIVADO/data/ip/xpm"
        scripts="$source/fpga/calibration/benchmark/ila_single"
        xvlog -sv "$xpm/xpm_cdc/hdl/xpm_cdc.sv" "$xpm/xpm_memory/hdl/xpm_memory.sv" \
            "$xpm/xpm_fifo/hdl/xpm_fifo.sv" "$scripts/suite_events.v" "$scripts/suite_events_tb.sv"
        xvlog "$XILINX_VIVADO/data/verilog/src/glbl.v"
        xelab work.suite_events_tb work.glbl -s suite_events_tb_sim
        xsim suite_events_tb_sim -runall | tee xsim-check.log
        grep -Fxq 'PASS native suite AXI timestamps' xsim-check.log
    )
fi

run_target() (
    set -euo pipefail
    target=$1
    key=$(printf '%s' "${target//-/_}" | tr '[:lower:]' '[:upper:]')
    key=RAMCAL_${key}_PREPARED
    prepared="$stage/prepared-$target"
    python3 -B "$source/fpga/calibration/benchmark/ila_single/stage-prepared.py" \
        "$source" "$prepared" "$target" "${!key:-}"
    cd "$source"
    unset FPGA_PROFILE FPGA_PLATFORM_RECEIPT FPGA_BENCHMARK_RESUME_SINGLE_ILA_RUN FPGA_BENCHMARK_IP_CACHE
    export FPGA_BAMBU_SETTINGS=
    FPGA_BENCHMARK_TARGET="$target" FPGA_BENCHMARK_PREPARED="$prepared" \
        FPGA_BENCHMARK_ILA_SINGLE=1 FPGA_BENCHMARK_ILA_TIMESTAMPS=1 FPGA_BENCHMARK_ILA_SUITE="$suite" \
        FPGA_BENCHMARK_ILA_AC=0 FPGA_BENCHMARK_PROFILE_COUNTERS=0 FPGA_BENCHMARK_PACKAGE_ONLY=0 \
        FPGA_BENCHMARK_PROFILE_TRACE_AC=0 FPGA_BENCHMARK_PROFILE_TRACE_A=0 \
        bash fpga/calibration/benchmark/build-hacc.sh "$stage/bundles/$target"
)

failures=0
for target in "${targets[@]}"; do
    echo "Starting $target. Log: $stage/$target.log"
    # A separate success status lets the campaign continue after a failed target.
    set +e
    run_target "$target" > "$stage/$target.log" 2>&1
    status=$?
    set -e
    echo "$status" > "$stage/$target.exit-code"
    echo "$target exit code: $status"
    if (( status != 0 )); then
        tail -n 25 "$stage/$target.log"
        failures=$((failures+1))
    else
        grep '^HACC bundle:' "$stage/$target.log" || true
    fi
done
echo "Campaign directory: $stage"
(( failures == 0 ))
