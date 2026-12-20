#!/usr/bin/env bash
# Copy to Git-ignored env.sh; replace generic installation paths locally.
export WORKSPACE_ROOT="${WORKSPACE_ROOT:-$HOME/thesis-workspace}"
export THESIS_STORE="${THESIS_STORE:-$WORKSPACE_ROOT/thesis-store}"
export WORK_ROOT="${WORK_ROOT:-$WORKSPACE_ROOT/work}"
# Optional status.sh --remote target and external paths (or use CLI overrides).
# export FERRANDI_HOST="${FERRANDI_HOST:-<user>@<ferrandi-host>}"
# export FERRANDI_STORE="${FERRANDI_STORE:-/path/to/remote/thesis-store}"
# export FERRANDI_WORK_ROOT="${FERRANDI_WORK_ROOT:-/path/to/remote/work}"
export VCS_HOME="${VCS_HOME:-/path/to/vcs}"
export VCS_TARGET_ARCH="${VCS_TARGET_ARCH:-amd64}"
export FPGA_PLATFORM_XCU55C="${FPGA_PLATFORM_XCU55C:-/path/to/xcu55c/platform.xpfm}"
export FPGA_PLATFORM_XCU280="${FPGA_PLATFORM_XCU280:-/path/to/xcu280/platform.xpfm}"
# The build wrapper auto-selects FPGA_PLATFORM_RECEIPT from fpga/profiles/
# for the selected board and memory. An explicit environment value overrides it.
# export FPGA_PLATFORM_RECEIPT="${FPGA_PLATFORM_RECEIPT:-/path/to/verified-platform-receipt.json}"
export J="${J:-8}"

# Source AMD 2022.2 first, then the pinned Bambu/Ramulator/Verilator environment.
source "/path/to/Xilinx/Vivado/2022.2/settings64.sh"
source "/path/to/Xilinx/Vitis/2022.2/settings64.sh"
export BAMBU_HLS="${BAMBU_HLS:-/path/to/PandA-bambu-ramulator21/install}"
source "$BAMBU_HLS/settings.sh"
# Default receipt verifies the pinned install; override for a custom installation.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export FPGA_TOOLCHAIN_RECEIPT="${FPGA_TOOLCHAIN_RECEIPT:-$REPO_ROOT/fpga/bambu-receipt.json}"
# Use an install from the pinned launcher or a registered library.
# Set FPGA_RAMULATOR_RECEIPT if its receipt lives outside the prefix.
export RAMULATOR2_DIR="${RAMULATOR2_DIR:-/path/to/ramulator21/install}"
export PATH="/path/to/pinned/verilator/bin:$PATH"

# Optional independent vendor-reference simulator installation and library cache.
# VCS_VIVADO should point to the Vivado 2022.2 binary used by the hardware build.
# export VCS_VIVADO="${VCS_VIVADO:-/path/to/Xilinx/Vivado/2022.2/bin/vivado}"
# export FPGA_VCS="${FPGA_VCS:-/path/to/vcs/bin}"
# export VCS_SIMLIB_DIR="${VCS_SIMLIB_DIR:-/path/to/reusable/vcs-simlib}"
