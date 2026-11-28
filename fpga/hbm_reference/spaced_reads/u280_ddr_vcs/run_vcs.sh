#!/usr/bin/env bash
set -eo pipefail
source /opt/Xilinx/Vivado/2022.2/settings64.sh
export VCS_HOME=/opt/synopsys/vcs/X-2025.06-SP2
export PATH="$VCS_HOME/bin:$PATH"
export VCS_TARGET_ARCH=linux64
unset VCS_ARCH_OVERRIDE
export SNPSLMD_LICENSE_FILE=${SNPSLMD_LICENSE_FILE:-2010@lmw-2d.polimi.it}
cd export/vcs
test "$(tail -1 sim_tb_top.sh)" = 'run $1 $2'
sed '$d' sim_tb_top.sh > vendor_functions.sh
source vendor_functions.sh
clock_format='%e wall_seconds; %U user_seconds; %S system_seconds'
seconds() { python3 -c 'import time; print(time.monotonic())'; }
elapsed() { awk -v start="$1" -v end="$(seconds)" 'BEGIN {printf "%.3f wall_seconds\n",end-start}'; }
start=$(seconds)
setup "" ""
compile > compile-steps.log 2>&1
elapsed "$start" > compile.time
/usr/bin/time -o elaborate.time -f "$clock_format" \
  vcs -full64 -t ps -licqueue -l elaborate.log xil_defaultlib.sim_tb_top xil_defaultlib.glbl -o sim_tb_top_simv
/usr/bin/time -o simulation.time -f "$clock_format" \
  ./sim_tb_top_simv -no_save -licqueue +samples=1000 +warmup=292 +csv=latencies.csv > simulation.log 2>&1
test "$(wc -l < latencies.csv)" -eq 1001
grep '^DDR4_SPACED_READS_PASS samples=1000 ' simulation.log
