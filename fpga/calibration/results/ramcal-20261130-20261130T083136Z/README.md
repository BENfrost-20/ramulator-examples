# HACC seven-mode sweep · 30 November 2026

Six matched images on U280 HBM, U280 DDR4 and U55C HBM at 100 MHz.
Each image completed seven smoke cases and 219 sweep launches. The CSVs
and logs in `runs/` retain the original measured rows. Each run's
manifest and interface UUIDs identify the exact image and memory mapping.

- [Run inventory](analysis/run-inventory.tsv)
- [Paired hardware comparisons](analysis/README.md)
- [Original acquisition checksums and provenance](provenance/)
- [Matching ILA archives](../ila-ac-20261130/README.md)
- [Calibrated simulation](../../../../validation/calibrated-sim-20261201/VALIDATION_REPORT.md)

The original bundle checksum lists identify all deployment inputs, including
the bitstreams. Simulation reads the six committed `sweep.csv` files.
