set -eo pipefail
out=$PWD
src="$HOME/thesis/toolchain-ramulator21-dca0351/PandA-bambu"
fixture="$src/panda_regressions/verilog/ramulator"
while tmux has-session -t =ramulator-memory-clock-gV1q9me0 2>/dev/null; do sleep 15; done
trap 'rc=$?; printf "%s\n" "$rc" > "$out/smoke-exit-code"; sha256sum -c "$out/hardware.sha256" >> "$out/hardware-check.log" 2>&1' EXIT
test "$(cat exit-code)" = 0
test "$(cat phase)" = installed
export BAMBU_HLS="$out/install"
source "$BAMBU_HLS/settings.sh"
export RAMULATOR2_DIR="$(cat "$out/ramulator-prefix")"
unset RAMULATOR2_CONFIG RAMULATOR2_LIBDIR RAMULATOR_OVERRIDE_CHANNELS BAMBU_IPC_FILENAME BAMBU_IPC_SIM_CMD
mkdir -p "$out/compiler-bin"
test -e "$out/compiler-bin/gcc" || ln -s /usr/bin/gcc-13 "$out/compiler-bin/gcc"
test -e "$out/compiler-bin/g++" || ln -s /usr/bin/g++-13 "$out/compiler-bin/g++"
export PATH="$out/compiler-bin:$HOME/thesis/toolchains/clang-13/bin:/opt/verilator/verilator-5.030/bin:$PATH"
export CC=gcc CXX=g++
ramlib="$RAMULATOR2_DIR/lib"
test -f "$ramlib/libramulator.so"
verilator --version
"$BAMBU_HLS/bin/bambu" --version
testdir="$out/transport-smoke"
mkdir "$testdir"
cd "$testdir"
installed_mdpi="$BAMBU_HLS/share/panda/libmdpi"
xml="$(find "$BAMBU_HLS/share" -name NC_TESTBENCH_IPs.xml -print -quit)"
if test -n "$xml"; then cmp "$src/etc/libtech/NC_TESTBENCH_IPs.xml" "$xml"; fi
cmp "$src/etc/libmdpi/mdpi_driver.cpp" "$installed_mdpi/mdpi_driver.cpp"
python3 -B "$fixture/extract.py" "$testdir/models.sv"
python3 -B - "$fixture" "$testdir" <<'PY'
from pathlib import Path
import re
import sys
fixture, output = map(Path, sys.argv[1:])
native = (fixture.parents[2] / "etc/libmdpi/configs/boards/alveo-u55c.yaml").read_text()
parts = native.split("  - impl: HBM12", 2)
assert len(parts) == 3
controller = parts[1].replace("read_buffer_size: 32", "read_buffer_size: 1").replace("write_buffer_size: 32", "write_buffer_size: 1")
config, count = re.subn(r"(?m)^(      - )1000(?=\n      command_cycles:)", r"\g<1>2500",
                        parts[0] + "  - impl: HBM12" + controller)
assert count == 1
(output / "hbm-2500ps.yaml").write_text(config)
PY
dpi="$(verilator -getenv VERILATOR_ROOT)/include/vltstd"
common=(-D__M64 -DVERILATOR -D__M_OUT_LVL=4 "-I$installed_mdpi/include" "-I$BAMBU_HLS/include/panda" "-I$dpi")
g++ -std=c++20 "${common[@]}" -DHAVE_RAMULATOR2 "-I$RAMULATOR2_DIR/include" "-I$RAMULATOR2_DIR/include/ramulator" \
   "$installed_mdpi/mdpi_driver.cpp" "$fixture/host.cpp" "-L$ramlib" "-Wl,-rpath,$ramlib" -lramulator -lpthread -o host > host-build.log 2>&1
gcc -c -std=c11 -D_GNU_SOURCE "${common[@]}" "$installed_mdpi/mdpi.c" -o mdpi.o
verilator --binary --timing --timescale 1ns/1ps -Wno-fatal -CFLAGS -std=c++20 -j 4 --top-module tb_transport \
   -GAXI=1 -GRF=27 -GWF=27 -GRR=27 -GWR=27 -GEXPECT_PERIOD_PS=2500 --Mdir "$testdir/obj" \
   "$testdir/models.sv" "$fixture/tb_transport.sv" -LDFLAGS "$testdir/mdpi.o" > verilator-build.log 2>&1
env -u LD_LIBRARY_PATH RAMULATOR2_CONFIG="$testdir/hbm-2500ps.yaml" BAMBU_IPC_SIM_CMD="$testdir/obj/Vtb_transport" \
  timeout 60 "$testdir/host" > transport.log 2>&1
python3 -B - <<'PY' | tee timing-summary.txt
from pathlib import Path
import re
log = Path("transport.log").read_text()
assert "PASS DRAM transport AXI=1 tCK=2500 ps RF=27 WF=27 RR=27 WR=27" in log
rows = re.findall(r"TIMING\s+(read|write) accepted=(\d+) submitted=(\d+) return_origin=(\d+) valid=(\d+) handshake=(\d+) ps", log)
assert len(rows) == 2 and {row[0].strip() for row in rows} == {"read", "write"}, rows
for name, accepted, submitted, origin, valid, handshake in rows:
    forward = int(submitted) - int(accepted)
    returned = int(valid) - int(origin)
    assert forward == returned == 27500, rows
    print(f"{name.strip()}: forward={forward} ps return={returned} ps (11 DRAM ticks each); AXI handshake at {handshake} ps")
PY
cd "$out"
python3 -B "$src/panda_regressions/hls/bambu_ramulator/run_tests.py" --bambu "$BAMBU_HLS/bin/bambu" \
  --case add/axi-bus --out "$out/hls-smoke" --jobs 1 --max-cycles 5000 --timeout 480 > hls-smoke.log 2>&1
sha256sum -c "$out/hardware.sha256"
printf '%s\n' verified > phase
