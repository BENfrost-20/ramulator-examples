# U55C AXI trace on HACC

> Historical reference. Run the commands on the [archived checkout](https://github.com/BENfrost-20/ramulator-examples/blob/af5862442fa018ff9acb5c652e1e129287b1f063/fpga/hbm_reference/board_trace/README.md), which contains the original sources.

This document records a historical Vivado 2024.2 experiment. Current Alveo
builds and calibration use [Vivado/Vitis 2022.2](../../TOOLCHAIN.md).
The [archived workflow](https://github.com/BENfrost-20/ramulator-examples/tree/6659629ae891e955d93833ca87013bf0cc2b63d9/fpga/hbm_reference/board_trace) records the original Vivado/Vitis build.

This experiment records the missing kernel-side AXI timestamps for
memory_probe_single, n=1, repetition 0, input bytes 03 00 00 00. The recorder
uses the rising ap_clk edge which samples START as cycle zero. It captures
the first VALID and the first VALID && READY handshake on AR, R, AW, W and B,
and the wrapper's DONE and DRAIN edges. It also records the AR/AW addresses,
IDs, WSTRB and response status. The host checks the oracle and all guard bytes
before publishing the result.

The source package stages a fresh copy of the measured FPGA wrapper and checks
all five baseline RTL SHA-256 values. The core, Bambu library and drain RTL
are copied verbatim. The wrapper adds a passive recorder and readback registers
from 0x90 through 0xe4. The original control offsets and counter conditions
remain intact. The phase and placement of the new image can still differ from
the baseline. The host requires a trace signature and rejects an incomplete,
duplicated, overflowing or inconsistent snapshot.

## Historical build on Ferrandi 1

The [original build instructions](https://github.com/BENfrost-20/ramulator-examples/tree/6659629ae891e955d93833ca87013bf0cc2b63d9/fpga/hbm_reference/board_trace#build-on-ferrandi-1)
document packaging, linking, routed timing and clock checks. The acquisition bundle
included the xclbin, host source, oracle, input RTL hashes, connectivity reports,
VCS reference trace and checksums.

## Historical acquisition on HACC

Extract the traced bundle into a new directory in the shared HACC home.
Set artifact to the absolute path of the archive uploaded from Ferrandi.

    run_dir=$(mktemp -d "$HOME/hacc-axi-trace.XXXXXX")
    tar -xzf "$artifact" -C "$run_dir"
    cd "$run_dir"
    sha256sum -c SHA256SUMS

On the reserved U55C node, enter the same run_dir. Source XRT, run
xrt-smi examine, and compare the shell and BDF with the reservation and the
bundle manifest. The expected shell is xilinx_u55c_gen3x16_xdma_base_3.
Set bdf to the PCI address of that reserved U55C.

    source /opt/hdev/cli/enable/xrt
    xrt-smi examine
    bash run_hacc.sh "$bdf"

The script builds the staged C++ host if necessary and deliberately loads the
traced image on that device. You can compile it ahead of the reservation with
python3 -B build.py on a host with the same XRT installation. The run writes
board-results.jsonl, board-axi.jsonl, input-1-0.bin, comparison.json, the
host log and node information under a fresh board-run directory.

## Interpret the result

The original_u55c_counters and instrumented_matches_original fields in
comparison.json refer to the historical 63/64 observation. The
[matched original and traced images](../evidence/probe_n1.json) later
reproduced 49/50 on HACC. Read vcs_minus_board_intervals_cycles to compare
the new trace with VCS. Positive values mean VCS was slower in that
interval. The intervals cover START to AR, AR to R, R to the later of AW/W,
that edge to B, B to DONE and DONE to DRAIN. They sum to the wrapper difference.
The board's VALID-to-handshake distances identify interface stalls.

Use alternating runs to check whether the original and traced images have
the same wrapper totals on the reservation. The interval comparison
describes the traced run. A kernel-side trace measures the
path through the shell and HBM together. Splitting those contributions on real
hardware also requires observation at the HBM-side interface.

Local verification used the real probe RTL with a synthetic AXI responder.
Original and traced wrapper counters matched, including a deliberately
staggered AW/W acceptance. AXI-Lite readback was checked against the
independently observed pins. The host decoder and comparison were exercised
with those captured events. Build probe-board-trace.uqm1l1 passed the
routed checks on Ferrandi and the probe passed on hacc-u55c-08. The HACC
runner uses XRT initialized in the calling shell.
