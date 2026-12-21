# C memory benchmark campaign

New Alveo builds use [Vivado/Vitis 2022.2](../TOOLCHAIN.md) on U55C, U280 and U250. Simulation uses [the pinned Ferrandi Ramulator 2.1](../TOOLCHAIN.md#ramulator-21).

Use the [portable C benchmark](benchmark/README.md) with a runtime mode and
matched base and ILA images for each platform, bank and clock configuration.
Run each mode in its own measurement window so the memory path
stays fixed while the traffic changes. Start on U55C HBM2. Use the existing
[one-word probe](memory_probe.c) as a functional smoke test.

| Stage | C modes | What to measure |
| --- | --- | --- |
| Isolated traffic | `repeat`, `chase`, `word-write` | Start with one outstanding transaction and controlled gaps. Establish the read and write transport baselines. In `chase`, each response supplies the next address. |
| Address patterns | `stride` | Compare a repeated address, contiguous words and wider strides. Use verified physical mapping for row and bank tests. |
| Partial writes | `byte-write` | Rotate the written byte lane. Check AXI `WSTRB` at both taps and verify that untouched bytes are preserved. |
| Load | `mixed`, `read4` | Interleave reads and writes to disjoint regions and issue reads to four independent regions. Compare throughput and backpressure with the isolated baselines. Use the trace to determine achieved overlap and burst lengths. |

For each run, record the seed, stride, buffer placement, operation count and
actual clocks. Preload the guarded buffer, warm up, record the case and drain
outstanding traffic. Check the checksum, written bytes and guards after the
window. For the nominal baseline, start with 64 warm-up transactions and at
least 1,024 valid samples per class. Repeat each condition independently.

Use the [ILA acquisition and analysis](benchmark/ila_single/README.md) to record AXI
at A and C and select the corresponding local or directional metrics.
Under load, report throughput, tail latency, stalls and outstanding depth.
See the [hardware evidence and measurement limits for Ramulator](../hbm_reference/evidence/alveo-ramulator21-ferrandi-20261127/README.md#hardware-evidence-for-campaign-calibration).

Change one variable at a time. Reserve one workload and one supported
accelerator frequency for validation after fitting. Follow U55C with U280
DDR4/HBM2 and a matched U250 DDR4 run to check what transfers across boards.

## Hardware results

- [U55C HBM2 seven-mode run on HACC (29 November 2026)](results/u55c-hbm2-suite-20261129/README.md)
- [U280 DDR4 spaced-read baseline on HACC (29 November 2026)](results/u280-ddr4-baseline-20261129/README.md)

Compare the paired U55C and U280 seven-mode sweeps with
[compare_sweeps.py](results/compare_sweeps.py). Pass the U280 acquisition
directory containing its original manifest and sweep CSV.

```bash
python3 fpga/calibration/results/compare_sweeps.py "$u280_run" > comparison.tsv
```

The output reports cycles per logical access and the U280/U55C ratio for
matched seeds. The pairing verifies both 100 MHz builds, memory mappings,
kernel source hashes, the full 219-launch matrix, logical traffic and
checksums. The U280 spaced-read baseline uses a different workload.


For same-board instrumentation comparisons, pass both original manifests
and sweep CSVs through the same comparator:

```bash
python3 fpga/calibration/results/compare_sweeps.py --base-run "$base_run" --ila-run "$ila_run"
```

This verifies matching board, bank, kernel clock, C fingerprints and scenario
matrices. It pairs shared seeds within each mode, size, iteration count and
stride. Repeated samples for a seed are paired by repetition order. The output
reports unmatched samples and the min, median and max for each variant, the
paired ILA-minus-base cycle delta and its percentage for `core_cycles` and
`drain_cycles`. Both captures must pass their functional checks and paired
traffic and checksums must agree. Observed dispersion includes run-to-run
variation. The CSV carries no refresh-phase timestamp.
