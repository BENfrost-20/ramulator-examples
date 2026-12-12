# HACC memory calibration results

| Dataset | Coverage | Contents |
| --- | --- | --- |
| [U55C HBM2 baseline · 29 Nov](u55c-hbm2-suite-20261129/README.md) | Seven-mode benchmark | Original smoke and sweep tables, build provenance and summary |
| [U280 DDR4 baseline · 29 Nov](u280-ddr4-baseline-20261129/README.md) | Spaced-read benchmark | Original results, build provenance and summary |
| [HACC sweep · 30 Nov](ramcal-20261130-20261130T083136Z/README.md) | U280 HBM, U280 DDR4 and U55C HBM | 1,314 launches across the base and ILA images, six manifests and paired analysis |
| [ILA A/C traces · 30 Nov](ila-ac-20261130/README.md) | Same targets | 48 captures, 260 matched transactions and archived sources |
| [XRT device counters · 1 Dec](ramcal-xrt-20261201T092330Z/README.md) | Same targets | 21 smoke cases, 657 sweep launches and device-counter summaries |
| [Calibrated simulation · 1 Dec](../../../validation/calibrated-sim-20261201/VALIDATION_REPORT.md) | Same three memory paths | Matched Verilator/Ramulator results, plots and cycle metrics |
| [Native timestamp single ILA · 9 Dec](ila-single-20261209/README.md) | U55C HBM[0], booking 100798, four isolated reads | Original capture and build receipts, aligned VCD, Bambu/Ramulator comparison and 900 MHz HBM2 profile |

The [current Bambu profiles](../../../validation/native-dram-clock-20261211/profiles/current/README.md)
cover the four board and memory combinations. Historical results retain
the platform and toolchain provenance for each acquisition.
