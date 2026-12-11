set -euo pipefail
out=$PWD
src="$HOME/thesis/toolchain-ramulator21-dca0351/PandA-bambu"
hw="$HOME/thesis/PandA-bambu-ferrandi/install/bin/bambu"
toolchains="$HOME/thesis/toolchains"
cmake="$HOME/thesis/tools/cmake-3.31.10-linux-x86_64/bin/cmake"
export PATH="$toolchains/clang-13/bin:/opt/verilator/verilator-5.030/bin:$PATH"
export GIT_TERMINAL_PROMPT=0
jobs=16
stage=submodules
trap 'rc=$?; printf "%s\n" "$rc" > "$out/exit-code"; sha256sum -c "$out/hardware.sha256" >> "$out/hardware-check.log" 2>&1 || true' EXIT
sha256sum "$hw" > hardware.sha256
git -C "$src" rev-parse HEAD > bambu-revision
git -C "$src/ext/ramulator2-no-spdlog" rev-parse HEAD > ramulator-revision
printf '%s\n' "$stage" > phase
git -C "$src" submodule update --init --recursive --jobs 6 > submodules.log 2>&1
git -C "$src" submodule status > submodules.txt
test -z "$(git -C "$src" status --porcelain --untracked-files=normal)"
stage=configure
printf '%s\n' "$stage" > phase
"$cmake" -S "$src" -B "$out/build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_C_COMPILER=/usr/bin/gcc-13 -DCMAKE_CXX_COMPILER=/usr/bin/g++-13 \
  -DCMAKE_C_COMPILER_LAUNCHER=/usr/bin/ccache -DCMAKE_CXX_COMPILER_LAUNCHER=/usr/bin/ccache \
  -DCMAKE_PREFIX_PATH="$toolchains/boost-1.83.0" -DCMAKE_INSTALL_PREFIX="$out/install" \
  -DPANDA_BUILD_RAMULATOR=ON -DPANDA_BUILD_EUCALYPTUS=OFF -DBUILD_TESTING=OFF \
  > configure.log 2>&1
stage=build
printf '%s\n' "$stage" > phase
mapfile -t targets < <(python3 -B - "$out/build/build.ninja" <<'TARGETS'
from pathlib import Path
import sys
lines = Path(sys.argv[1]).read_text().splitlines()
def phony(name):
    prefix = f"build {name}: phony "
    return next(line[len(prefix):].split() for line in lines if line.startswith(prefix))
assert "src/ramulator_config_unit" in phony("src/all")
for target in phony("all"):
    if target == "src/all":
        for item in phony(target):
            if item != "src/ramulator_config_unit":
                print(item)
    else:
        print(target)
TARGETS
)
test "${#targets[@]}" -gt 10
nice -n 8 "$cmake" --build "$out/build" --parallel "$jobs" --target "${targets[@]}" panda_ramulator > build.log 2>&1
stage=install
printf '%s\n' "$stage" > phase
"$cmake" --install "$out/build" > install.log 2>&1
"$out/install/bin/bambu" --version > bambu-version.log
ram=$(bash "$src/.github/scripts/find-shipped-ramulator.sh" "$out/install")
printf '%s\n' "$ram" > ramulator-prefix
sha256sum "$out/install/bin/bambu" "$(find "$ram" -name libramulator.so -print -quit)" > simulation.sha256
sha256sum -c hardware.sha256 > hardware-check.log
printf '%s\n' installed > phase
