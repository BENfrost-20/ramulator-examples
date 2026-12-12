#!/usr/bin/env bash
# Build and export one board image for all runtime benchmark modes.
set -eo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
export FPGA_REPO_ROOT="$root"
config=${FPGA_BUILD_ENV:-"$root/fpga/build.env.example.sh"}
source "$config"
for setup in "${FPGA_BAMBU_SETTINGS:-}" "${FPGA_VITIS_SETTINGS:-}" "${FPGA_VIVADO_SETTINGS:-}"; do
    if [[ -n "$setup" ]]; then source "$setup"; fi
done
set -u
export PATH="${FPGA_CLANG_BIN:?Configure clang 13}:$PATH"
export CLOCK_PERIOD_NS=10
target=${FPGA_BENCHMARK_TARGET:-u55c}
case "$target" in
    u55c)
        board=xcu55c
        memory='HBM[0]'
        ;;
    u280-hbm)
        board=xcu280
        memory='HBM[0]'
        export FPGA_PLATFORM_XCU280="${FPGA_PLATFORM_XCU280:-/opt/xilinx/platforms/xilinx_u280_gen3x16_xdma_1_202211_1/xilinx_u280_gen3x16_xdma_1_202211_1.xpfm}"
        ;;
    u280-ddr)
        board=xcu280
        memory='DDR[0]'
        export FPGA_PROFILE="${FPGA_PROFILE:-$root/fpga/profiles/boards-u280-ddr.json}"
        export FPGA_PLATFORM_XCU280="${FPGA_PLATFORM_XCU280:-/opt/xilinx/platforms/xilinx_u280_gen3x16_xdma_1_202211_1/xilinx_u280_gen3x16_xdma_1_202211_1.xpfm}"
        ;;
    u250-ddr)
        board=xcu250
        memory='DDR[0]'
        platform_name=xilinx_u250_gen3x16_xdma_4_1_202210_1
        export FPGA_PLATFORM_XCU250="${FPGA_PLATFORM_XCU250:-$HOME/.fpga/platforms/u250/opt/xilinx/platforms/$platform_name/$platform_name.xpfm}"
        ;;
    *)
        echo "Unknown benchmark target: $target (expected u55c, u280-hbm, u280-ddr or u250-ddr)" >&2
        exit 2
        ;;
esac
export FPGA_PLATFORM_RECEIPT="${FPGA_PLATFORM_RECEIPT:-$root/fpga/profiles/$target-2022.2.json}"
export FPGA_XCLBINUTIL="${FPGA_XCLBINUTIL:-/opt/xilinx/xrt/bin/xclbinutil}"

archive_dir=${1:?Usage: bash build-hacc.sh ABSOLUTE_ARCHIVE_DIR}
if (( $# != 1 )) || [[ "$archive_dir" != /* ]]; then
    echo 'Usage: bash build-hacc.sh ABSOLUTE_ARCHIVE_DIR' >&2
    exit 2
fi
if [[ $("$FPGA_VIVADO" -version) != *'Vivado v2022.2 '* ||
      $("$FPGA_VPP" --version) != *'v++ v2022.2 '* ]]; then
    echo 'This benchmark requires Vivado and Vitis 2022.2.' >&2
    exit 2
fi
ila=${FPGA_BENCHMARK_ILA_AC:-0}
if [[ "$ila" != 0 && ( "$ila" != 1 ||
      -n ${FPGA_BENCHMARK_IP_CACHE:-} ) ]]; then
    echo 'A/C ILA requires a supported target with fresh IP synthesis.' >&2
    exit 2
fi
profile=${FPGA_BENCHMARK_PROFILE_COUNTERS:-0}
if [[ "$profile" != 0 && ( "$profile" != 1 || "$ila" == 1 ) ]]; then
    echo 'Hardware profiling counters require a separate non-ILA image.' >&2
    exit 2
fi
trace_ac=${FPGA_BENCHMARK_PROFILE_TRACE_AC:-0}
if [[ "$trace_ac" != 0 && ( "$trace_ac" != 1 || ( "$target" != u250-ddr && "$target" != u280-ddr ) || "$profile" != 0 || "$ila" != 0 ) ]]; then
    echo 'Native XRT A/C trace requires a dedicated U250 or U280 DDR[0] image.' >&2
    exit 2
fi
trace_a=${FPGA_BENCHMARK_PROFILE_TRACE_A:-0}
if [[ "$trace_a" != 0 && ( "$trace_a" != 1 || ( "$target" != u55c && "$target" != u280-hbm && "$target" != u250-ddr ) ||
      "$ila" != 1 || "$profile" != 0 || "$trace_ac" != 0 ) ]]; then
    echo 'Kernel XRT trace requires a supported A/C ILA variant.' >&2
    exit 2
fi
single_ila=${FPGA_BENCHMARK_ILA_SINGLE:-0}
timestamps=${FPGA_BENCHMARK_ILA_TIMESTAMPS:-0}
suite=${FPGA_BENCHMARK_ILA_SUITE:-0}
if [[ "$single_ila" != 0 && ( "$single_ila" != 1 || ( "$timestamps" != 1 && "$target" != u55c ) || "$ila" != 0 ||
      "$profile" != 0 || "$trace_ac" != 0 || "$trace_a" != 0 ||
      -n ${FPGA_BENCHMARK_IP_CACHE:-} || "${FPGA_BENCHMARK_PACKAGE_ONLY:-0}" == 1 ) ]]; then
    echo 'Single ILA requires fresh IP synthesis. Select the timestamp variant on U280 or U250.' >&2
    exit 2
fi
if [[ "$timestamps" != 0 && ( "$timestamps" != 1 || "$single_ila" != 1 ) ]]; then
    echo 'Native timestamps require a single-ILA link.' >&2
    exit 2
fi
if [[ "$suite" != 0 && ( "$suite" != 1 || "$timestamps" != 1 ) ]]; then
    echo 'Suite tracing requires native timestamps.' >&2
    exit 2
fi
if [[ ( "$single_ila" == 1 || "$profile" == 1 || "$trace_ac" == 1 || "$trace_a" == 1 ) && -z ${FPGA_BENCHMARK_PREPARED:-} ]]; then
    echo 'Set FPGA_BENCHMARK_PREPARED to a verified, packaged benchmark XO.' >&2
    exit 2
fi
mkdir -p "$root/.fpga" "$archive_dir"
artifact_target="$target"
if [[ "$single_ila" == 1 ]]; then artifact_target="$target-single-ila"; fi
if [[ "$timestamps" == 1 ]]; then artifact_target="$target-single-ila-timestamps"; fi
if [[ "$suite" == 1 ]]; then artifact_target="$target-single-ila-suite"; fi
if [[ "$ila" == 1 ]]; then artifact_target="$target-ila-ac"; fi
if [[ "$profile" == 1 ]]; then artifact_target="$target-xrt-counters"; fi
if [[ "$trace_ac" == 1 ]]; then artifact_target="$target-xrt-trace-ac"; fi
if [[ "$trace_a" == 1 ]]; then artifact_target="$target-xrt-trace-ila-ac"; fi
resume_run=${FPGA_BENCHMARK_RESUME_SINGLE_ILA_RUN:-}
if [[ -n "$resume_run" ]]; then
    if [[ "$single_ila" != 1 || "$resume_run" != /* || ! -d "$resume_run/hw" ]]; then
        echo 'Set the single-ILA resume directory to an existing absolute benchmark work directory.' >&2
        exit 2
    fi
    run=$resume_run
    case ${FPGA_BENCHMARK_RESUME_SINGLE_ILA_STEP:-opt_design} in
        opt_design) resume_step=opt_design; campaign_log=campaign-opt-resume.log ;;
        write_bitstream) resume_step=write_bitstream; campaign_log=campaign-bitstream-resume.log ;;
        *) echo 'Single-ILA resume step must be opt_design or write_bitstream.' >&2; exit 2 ;;
    esac
else
    run=$(mktemp -d "$root/.fpga/hacc-memory-benchmark-$artifact_target.XXXXXXXX")
    campaign_log=campaign-build.log
fi
echo "Benchmark work directory: $run"
exec > >(tee "$run/$campaign_log") 2>&1
runner="$root/fpga/run.sh"
prepared=${FPGA_BENCHMARK_PREPARED:-}
if [[ -z "$prepared" ]]; then
    generation=${FPGA_BENCHMARK_GENERATION:-}
    if [[ -z "$generation" ]]; then
        "$runner" generate --board "$board" --tests memory_benchmark --output "$run/generated"
        generation="$run/generated/memory_benchmark/generation.json"
    fi
    rtl_dir=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["rtl_dir"])' "$generation")
    prepared="$run/prepared"
    "$runner" prepare --board "$board" --tests memory_benchmark --rtl-dir "$rtl_dir" \
        --generation "$generation" --fix-adapter-log2 --output "$prepared"
    "$runner" package --prepared "$prepared"
fi
if [[ ${FPGA_BENCHMARK_PACKAGE_ONLY:-0} == 1 ]]; then
    echo "Benchmark prepared directory: $prepared"
    echo "Out-of-context timing report: $prepared/ooc-timing.rpt"
    grep -A3 -m1 "WNS(ns)" "$prepared/ooc-timing.rpt"
    exit 0
fi
python3 - "$prepared/manifest.json" "$board" <<'PYTHON'
import json
from pathlib import Path
import sys

manifest = json.loads(Path(sys.argv[1]).read_text())
generation = manifest.get("generation", {})
if (generation.get("case"), generation.get("board"), generation.get("period_ns")) != (
        "memory_benchmark", sys.argv[2], 10):
    raise SystemExit("Prepared benchmark does not match the requested board and 100 MHz clock")
PYTHON
link_options=()
link="$prepared/hw"
if [[ "$single_ila" == 1 ]]; then
    link="$run/hw"
    link_options+=(--ila-single)
    if [[ "$timestamps" == 1 ]]; then link_options+=(--ila-timestamps); fi
    if [[ "$suite" == 1 ]]; then link_options+=(--ila-suite); fi
    if [[ -n "$resume_run" ]]; then link_options+=(--resume-single-ila-from "$resume_step"); fi
fi
if [[ "$ila" == 1 ]]; then
    # Use a new link directory for an instrumented image.
    link="$run/hw"
    link_options+=(--ila-ac)
fi
if [[ "$profile" == 1 ]]; then
    link="$run/hw"
    link_options+=(--profile-counters)
fi
if [[ "$trace_ac" == 1 ]]; then
    link="$run/hw"
    link_options+=(--profile-trace-ac)
fi
if [[ "$trace_a" == 1 ]]; then link_options+=(--profile-trace-a); fi
if [[ -n ${FPGA_BENCHMARK_SYNTH_JOBS:-} ]]; then
    link_options+=(--synth-jobs "$FPGA_BENCHMARK_SYNTH_JOBS")
fi
if [[ -n ${FPGA_BENCHMARK_IP_CACHE:-} ]]; then
    link_options+=(--ip-cache "$FPGA_BENCHMARK_IP_CACHE")
fi
"$runner" link --prepared "$prepared" --target hw --link-dir "$link" \
    --memory "m_axi_0=$memory" "${link_options[@]}"

mkdir "$link/timing"
"$FPGA_XCLBINUTIL" --info --input "$link/fpga_kernel.xclbin" > "$link/timing/xclbin-info.txt"
checkpoint="$link/temp/link/vivado/vpl/prj/prj.runs/impl_1/level0_wrapper_routed.dcp"
test -s "$checkpoint"
clock_check=()
if [[ "$target" == u250-ddr || "$single_ila" == 1 ]]; then clock_check=(10); fi
if [[ "$trace_ac" == 1 ]]; then
    clock_check=(10 "$root/fpga/calibration/benchmark/xrt_trace/topology.tcl" "$target")
fi
(
    cd "$link/timing"
    "$FPGA_VIVADO" -mode batch -nojournal -nolog -source "$root/fpga/tcl/check_implementation.tcl" \
        -tclargs "$checkpoint" "$PWD" "${clock_check[@]}" > check.log 2>&1
)
python3 - "$link" "$target" <<'PY'
import hashlib
import json
from pathlib import Path
import re
import sys

directory = Path(sys.argv[1])
receipt = directory / "build.json"
report_names = ("route-status.rpt", "implementation-timing.rpt", "implementation-drc.rpt",
                "xclbin-info.txt")
reports = {name: (directory / "timing" / name).read_bytes() for name in report_names}
if any(not data for data in reports.values()):
    raise SystemExit("Missing routed implementation report contents")
metadata = reports["xclbin-info.txt"].decode()
target = sys.argv[2]
clocks = {} if target == "u250-ddr" else {"DATA_CLK": 100}
if target in ("u55c", "u280-hbm"):
    clocks["hbm_aclk"] = 450
for name, expected in clocks.items():
    pattern = rf"(?m)^ *Name: *{name} *\n[^\n]*\n[^\n]*\n *Frequency: *{expected} MHz *$"
    if not re.search(pattern, metadata):
        raise SystemExit(f"Missing checked xclbin clock: {name} at {expected} MHz")
interfaces = {
    "u55c": ("b7ac1abe1e3e1cb686d5a81232452676", "HBM[0]", "MEM_HBM"),
    "u280-hbm": ("fb2b2c5a19ed63593fea95f51fbc8eb9", "HBM[0]", "MEM_HBM"),
    "u280-ddr": ("fb2b2c5a19ed63593fea95f51fbc8eb9", "bank0", "MEM_DRAM"),
    "u250-ddr": ("a8880c2311a2a42b5fb76899d385acee", "bank0", "MEM_DDR4"),
}
expected_uuid, bank, kind = interfaces[target]
uuid = re.search(r"(?mi)^ *UUID \(IINTF\): *([0-9a-f-]+) *$", metadata)
if not uuid or uuid[1].replace("-", "").lower() != expected_uuid:
    raise SystemExit(f"{target}: unexpected HACC application interface UUID")
mapping = rf"(?m)^ *Argument: *base0 *\n[^\n]*\n *Port: *m_axi_0 *\n *Memory: *{re.escape(bank)} \({kind}\) *$"
if not re.search(mapping, metadata):
    raise SystemExit(f"{target}: base0 is not bound to the expected physical memory")
build = json.loads(receipt.read_text())
build["implementation_timing"] = "Routed Vivado 2022.2 setup, hold and route checks passed."
build["implementation_reports_sha256"] = {
    name: hashlib.sha256(data).hexdigest() for name, data in reports.items()
}
if "xrt_profile_trace_ac" in build:
    audit = directory / "timing" / "xrt-trace-topology.tsv"
    build["xrt_profile_trace_ac"]["topology_sha256"] = hashlib.sha256(audit.read_bytes()).hexdigest()
updated = receipt.with_suffix(".tmp")
updated.write_text(json.dumps(build, indent=2) + "\n")
updated.replace(receipt)
PY
"$runner" bundle --prepared "$prepared" --link-dir "$link" --output "$archive_dir/${run##*/}.tar.gz"
