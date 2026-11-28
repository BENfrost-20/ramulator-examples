# U55C HBM2 replay with VCS at 70 °C

On 27 November 2026, Ferrandi replayed the 1,000-read, 100 MHz probe
with VCS X-2025.06-SP2 and the AMD model at 70 °C. The run used 292
additional warm-up cycles and the existing SmartConnect simulation
export. It did not build a new hardware image.

The absolute medians are 26 cycles for [U55C hardware](../spaced_reads_u55c_08.csv),
38 for [VCS at 70 °C](vcs-70c-latencies.csv) and 5 for
[Ramulator 2.1 at 1800 MT/s](../u55c-ramulator21-ferrandi-20261127/ramulator-2.1/matched-rate-1800/phase-292/latencies.csv).
The timed Ramulator replay reproduced the linked trace byte for byte.
The VCS slow-read period changes from about 1.95 µs in the
[historical 86 °C replay](../spaced_reads_u55c_vcs.csv) to 3.90 µs,
matching the period observed on hardware. The hardware temperature
was not recorded.

- [Latency quantiles, aligned CDF gaps and recurrence](comparison.tsv)
- [Absolute and median-aligned latency curves](latency-cdf.pdf)
- [Preparation, compilation and execution times](timings.tsv)
- [VCS run instructions](../../PROBE.md#spaced-reads-in-vcs-with-the-amd-hbm-model)

Ferrandi outputs are under `$HOME/thesis/u55c-vcs-70c.AMM5AA`.
`run/simulation.json` records 1,000 samples, 3,210.620416 seconds of
wall time and 6,077,150,000 ps of simulated time. The model reported a
raw temperature value of 70 at completion. The historical hardware
image is under `$HOME/hbm-spaced-build.U75LhB/build.l06VB3`, UUID
`83912a63-ca24-2f6a-30fe-5a7de09a7491`.
