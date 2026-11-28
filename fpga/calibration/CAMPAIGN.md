# C memory benchmark campaign

New Alveo builds use [Vivado/Vitis 2022.2](../TOOLCHAIN.md) on U55C, U280 and U250. Simulation uses [the pinned Ferrandi Ramulator 2.1](../TOOLCHAIN.md#ramulator-21).

Use the [portable C benchmark](benchmark/README.md) with a runtime mode and
one bitstream per platform and clock configuration. Run each mode in its own measurement window so the memory path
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

Record AXI at the accelerator output (A) and memory-controller ingress (C).
Use paired events on a verified common timebase for the four nominal
transport delays. Under load, report throughput, tail latency, stalls and
outstanding depth. The C modes define logical accesses. The AXI traces show
how the generated hardware actually issues them.

Change one variable at a time. Reserve one workload and one supported
accelerator frequency for validation after fitting. Follow U55C with U280
DDR4/HBM2 and a matched U250 DDR4 run to check what transfers across boards.
