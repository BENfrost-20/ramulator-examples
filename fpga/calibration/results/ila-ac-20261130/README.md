# HACC A/C ILA calibration · 30 November 2026

Two snapshots cover U55C HBM2, U280 HBM2, and U280 DDR4. They contain
48 accepted captures and 260 matched transactions, with zero reported CDC
loss. The first snapshot has 21 captures and an unverified booking ID. The
second has 27 captures from booking 99877.

| Snapshot | Original acquisition archive | Capture report |
| --- | --- | --- |
| Early capture | [ILA archive](captures/ila-ramcal-20261130-20261130T093543Z.tar.gz) | [Report](analysis/ila-ramcal-20261130-report.md) |
| Booking 99877 | [ILA archive](captures/ila-ramcal-99877-20261130T111325Z.tar.gz) | [Report](analysis/ila-ramcal-99877-report.md) |

The original archives contain the raw Hardware Manager CSVs, acquisition and
analysis scripts, tap definitions, decoded traces, host checks, and capture
provenance. Their internal manifests verify 501 and 589 files respectively.
The [transaction table](analysis/transazioni.tsv), [per-launch table](analysis/per-lancio.tsv),
and [per-pattern table](analysis/per-pattern.tsv) were regenerated from both
archives and checked against the campaign outputs.

The A and C probes used independent triggers. The difference between the
local intervals estimates round-trip transport for a matched pair. Absolute
one-way components require synchronized timestamps. The 40 HBM write
transactions with backpressure are descriptive samples. The paired table
includes `read4` only after verifying a peak depth of one read at both taps.

## Build and deployment provenance

The [exact source snapshots](https://github.com/BENfrost-20/ramulator-examples/tree/c78efff7feef122f19074e646c803b1fe8bc935d/fpga/calibration/results/ila-ac-20261130/sources) are pinned to Git commit
`c78efff7feef122f19074e646c803b1fe8bc935d`. They contain the benchmark, RTL, build scripts, host
sources and deployment inputs from the three matching Ferrandi checkouts.
The underlying build revision was `fcdfb26b88764aaf527422e4c04c31ab42180a1a`.
The original snapshot includes a checksum list for the archived files.

The [deployment manifests and timing reports](sources/) and
[bundle provenance](bundle-provenance.json) record the original archive
hashes, xclbin UUIDs, XO hashes and routed timing. The per-deployment
checksum lists describe the original full bundles.

## Verify and regenerate

From this directory, verify the published files and extract both snapshots
into a new directory.

```bash
shasum -a 256 -c SHA256SUMS
captures=$(mktemp -d)
for archive in captures/*.tar.gz; do
  tar -xzf "$archive" -C "$captures"
done
PYTHONDONTWRITEBYTECODE=1 python3 analysis/calculate.py "$captures" "$captures/recomputed"
```
