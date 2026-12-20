# Full prepared accelerator + calibrated Ramulator2

```bash
./scripts/03_run_calibration.sh --prepared /absolute/path/to/prepared-1/rtl \
  --board xcu280 --memory hbm --matrix scripts/matrices/calibration_matrix.json \
  --cases memory_benchmark_repeat --no-vcd
```

This is the only calibration simulation path. `--prepared` is mandatory.
`--memory` selects one of the two repository-owned profiles in
[profiles](../profiles/README.md). `--config` and `--calibration` are independent
explicit overrides; no installed compiler, compiler receipts or simulation
licenses are required. The exact prepared source bytes are snapshotted without
rewriting RTL. One C++17 Verilator executable is built per invocation and reused
for all matrix cases compatible with that RTL. Each case resets RTL, buffer and
Ramulator in a fresh process. Dry-run validates inputs without vendor tools or
creating artifacts; detached sessions use the shared environment-safe launcher.

## Timing and transport

`native_configuration` passes native lowercase frontend/memory_system YAML
through, and expands legacy YAML using the pinned library adapter. External
frontend and clock_ratio=1 are enforced; there is no ideal-memory fallback.
An integer femtosecond phase keeps accelerator and DRAM clocks synchronized.

XML schema_version=1 is strict: identity, all four finite nonnegative delay
attributes, accelerator/AXI frontend clocks, and an identified profile are
required. Unknown correction elements fail, rather than being ignored.
Accelerator and AXI frontend periods must match the effective RTL clock. Optional
DRAM frequency must agree within the source backend's picosecond precision.

The observed reference semantics are from PandA-bambu `ramulator_config.cpp`
and `NC_TESTBENCH_IPs.xml`: exact decimal ns are rounded upward to integer fs,
then upward to DRAM ticks. On each DRAM tick memory advances, callbacks are
collected, then eligible descriptors issue. AR acceptance starts read-forward;
AW and W acceptance each start write-forward independently; both must expire.
All beats of an AR burst share its forward deadline. Read callbacks start
read-return. Enqueue of the final write beat starts write-return. Responses
become visible at the subsequent accelerator sampling boundary, remain stable
under backpressure, and carry the original IDs. There is no extra scalar delay
or automatic fit to VCS cycles. This is a direct accelerator AXI memory model,
not the Vitis shell, physical hardware, or encrypted vendor memory simulator.

## Functional and evidence contract

The existing HACC oracle/initializer headers are copied unchanged into the build
include directory. The byte buffer uses base 4096 and 64 constant guard words on
each side. Every output byte and guard is checked, in addition to the hardware
checksum and signature. Core/drain counters are read using the unchanged ABI.
AXI AR/AW handshakes are counted at the real m_axi_0 boundary: the wrapper does
not export AXI transaction-count registers.

The bounded 32-bit AXI4 slave supports FIXED/INCR/WRAP bursts, narrow/unaligned
transfers, independent AW/W, WSTRB/WLAST, response and queue backpressure. Reserved
encodings, unmapped bytes and 4-KiB crossing bursts fail. WSTRB contiguous runs
are submitted separately, in order, as in the native reference backend. DRAM
counters count accepted request fragments, while AXI counters count bursts;
they are not counts of physical DRAM commands. Writes commit and acknowledge
Ramulator enqueue plus calibrated return, not physical persistence. Read data
is retained at Ramulator submission, not after a later conflicting write.

Missing initialization, zero elapsed DRAM ticks, timeouts, protocol faults,
checksum/signature errors and guard/output mismatches fail the case. VCDs are
optional. Per-case metrics and manifest retain YAML/XML copies and hashes,
identity, raw ns, resolved fs/DRAM ticks, exact prepared RTL hashes, library
receipt, Verilator identity, commands and separate build/execute timing.
Per-case build_time_s refers to the same shared build: do not sum it over cases.
The standalone C++ model tests are offline regressions, not real DRAM evidence.
