#!/usr/bin/env bash
# Copy to env.sh and configure installation prefixes.
export BAMBU_HLS="/path/to/PandA-bambu-ramulator21/install"
source "$BAMBU_HLS/settings.sh"
# Use an install from the pinned launcher or a registered library.
# Set FPGA_RAMULATOR_RECEIPT if its receipt lives outside the prefix.
export RAMULATOR2_DIR="/path/to/ramulator21/install"
# Keep experiment artifacts outside the repository.
export THESIS_STORE="$HOME/thesis-store"
