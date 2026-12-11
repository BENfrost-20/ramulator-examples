set -eo pipefail
out=$PWD
src="$HOME/thesis/toolchain-ramulator21-dca0351/PandA-bambu"
trap 'rc=$?; printf "%s\n" "$rc" > "$out/hls-smoke-retry-exit-code"; sha256sum -c "$out/hardware.sha256" >> "$out/hardware-check.log" 2>&1' EXIT
source "$out/install/settings.sh"
export RAMULATOR2_DIR="$(cat "$out/ramulator-prefix")"
export PATH="$out/verilator-env/bin:$out/compiler-bin:$HOME/thesis/toolchains/clang-13/bin:$PATH"
export CC=gcc CXX=g++
unset RAMULATOR2_CONFIG RAMULATOR2_LIBDIR RAMULATOR_OVERRIDE_CHANNELS BAMBU_IPC_FILENAME BAMBU_IPC_SIM_CMD
python3 -B "$src/panda_regressions/hls/bambu_ramulator/run_tests.py" --bambu "$out/install/bin/bambu" \
  --case add/axi-bus --out "$out/hls-smoke-cxx20" --jobs 1 --max-cycles 5000 --timeout 480
sha256sum -c "$out/hardware.sha256"
printf '%s\n' verified > phase
