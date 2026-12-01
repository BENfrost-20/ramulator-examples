# HACC XRT device counters · 1 December 2026

Booking **99958**. This campaign recorded XRT device counters with separate
smoke and sweep stages. Each target passed all seven smoke modes and all
219 sweep launches.

| Target | Smoke | Sweep |
| --- | --- | --- |
| U280 DDR4 | [7 cases](runs/u280-ddr/smoke/smoke.csv) | [219 launches](runs/u280-ddr/sweep/sweep.csv) |
| U280 HBM | [7 cases](runs/u280-hbm/smoke/smoke.csv) | [219 launches](runs/u280-hbm/sweep/sweep.csv) |
| U55C HBM | [7 cases](runs/u55c-hbm/smoke/smoke.csv) | [219 launches](runs/u55c-hbm/sweep/sweep.csv) |

Run directories retain the raw XRT summaries, CSVs, logs, configuration and
manifest. The two collection archives repeated both U280 runs. The retained
copies were checked byte for byte before deduplication. The
[archive hashes](original-archives.sha256) and original deployment
checksum lists identify the inputs, including bitstreams. These XRT logs
report counters; transaction latency calibration uses the
[separate ILA captures](../ila-ac-20261130/README.md).
