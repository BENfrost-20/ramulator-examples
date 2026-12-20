# Full prepared accelerator + Ramulator2

Run through `scripts/03_run_calibration.sh --mode kernel-verilator --prepared RTL_DIR`.
The default mode remains `bambu-mdpi`. No Bambu invocation, FPGA synthesis or VCS
license is required in the new mode. Ramulator headers/library and provenance are
verified by `tools.ramulator.verify_install` before building. Select an explicit,
self-contained `--config` for U280 DDR; other targets retain the board defaults.

Example from the repository root:

```bash
./scripts/03_run_calibration.sh --mode kernel-verilator \
  --prepared /absolute/path/to/prepared-1/rtl --board xcu280 --memory hbm \
  --matrix scripts/matrices/calibration_matrix.json \
  --cases memory_benchmark_repeat --no-vcd
```

Without `--cases`, a matrix is filtered to the kernel actually implemented by
the prepared RTL. One Verilator executable is built per invocation and reused
for all compatible cases. Each case starts a fresh process, RTL reset, buffer
and Ramulator instance. `--dry-run` performs source/CLI validation without a
compiler, simulator, Ramulator installation, output directories or registration.
The shell wrapper and `--detach --session NAME` use the existing environment
loading and detached launcher.

## Measurement contract

- The exact prepared source bytes are snapshotted without rewriting RTL.
  This includes the wrapper, AXI-Lite control, drain tracker and Bambu core.
- ABI offsets/status come from `fpga/abi.json`; benchmark offsets come from
  `fpga.prepare.BENCHMARK_REGISTERS`. Completion requires CORE_DONE and DRAINED,
  BUSY clear, no ERROR, the expected generation, and empty AXI request queues.
- Core/drain cycles and benchmark checksum/signature are read over AXI-Lite.
  The wrapper does **not** export AXI transaction-count registers: AR/AW
  handshakes are counted at the actual `m_axi_0` boundary, as in VCS.
- The existing HACC initializer/oracle headers are copied unchanged into the
  build directory. Input data is little-endian, with 64 constant guard words
  on each side and base address 4096. The complete buffer, including guards,
  is checked after draining, independently of the RTL checksum.
- The AXI slave supports FIXED/INCR/WRAP bursts up to 256 beats, 1/2/4-byte
  transfers, independent AW/W acceptance, WSTRB, WLAST, IDs, response
  backpressure and Ramulator queue backpressure. Reserved encodings, unmapped
  bytes and 4-KiB crossing bursts fail. Responses are ordered; a single read
  burst is outstanding, while write address/data channels have bounded FIFOs.
- Read bytes are snapshotted on AR acceptance, then released only after the
  corresponding Ramulator callback. Writes commit and acknowledge upon
  Ramulator enqueue, matching MDPI; B is **not** a DRAM persistence fence.
  DRAM request counters count accepted beat requests, not ACT/RD/WR commands;
  AXI counters count bursts, so they can differ for multi-beat traffic.
- Both frontend and memory-system clock ratios are one. Integer femtoseconds
  track fractional accelerator/DRAM ratios without floating-point phase drift.
  DRAM tCK is recovered at its original integer-picosecond precision, as in MDPI.
- `--bridge-latency-cycles N` adds N accelerator cycles to each read-response
  eligibility time after its callback, and to each B response after final-beat
  enqueue. The default is **zero**; no shell, SmartConnect, CDC or calibration
  correction is inferred. This is a fixed response delay, not a fabric model.
- `dram_ticks` spans the start control transaction through completion/counter
  readback. Core/drain counters retain the unchanged hardware ABI convention.
- Missing initialization, zero elapsed DRAM ticks, timeouts, protocol faults,
  checksum/signature failures and modified guard/output bytes fail the case.

The manifest records the build command, exact prepared source hashes, library
receipt, YAML hash, Verilator version/path/hash, explicit bridge delay, and build
and execution times. `case_metrics.tsv` uses the existing sim_runs columns;
additional AXI/checksum/DRAM-tick evidence is in `extra_json`. Per-case
`build_time_s` references the **same shared build**; use the manifest total,
not the sum of those repeated references. `--no-vcd` avoids waveform overhead.

`test_model.cpp` is an offline protocol/oracle regression, not a substitute for
the real-library/real-prepared-RTL smoke. Production code is standard C++17.
