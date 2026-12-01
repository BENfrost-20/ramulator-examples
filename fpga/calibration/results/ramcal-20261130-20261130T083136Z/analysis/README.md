# HACC calibration results from 30 November 2026

Recreate all TSV files from the repository root.

```bash
snapshot=fpga/calibration/results/ramcal-20261130-20261130T083136Z
output=$(mktemp -d)
python3 -B "$snapshot/analysis/analyze_campaign.py" "$snapshot" "$output"
```

- `run-inventory.tsv` records start time, node, BDF, memory, runtime image UUID,
  routed timing, passed runs and available A/C captures.
- `paired-launches.tsv` joins matching mode, buffer length, operation count,
  stride, seed and repetition. Each match requires identical traffic counts
  and checksums.
- `paired-summary.tsv` groups those matches by mode. Cycles per logical access
  divide core cycles by the sum of logical reads and writes per launch.
  Percentages are the candidate's change relative to the reference,
  calculated per launch before taking the median.
- The base versus ILA tables include paired core and drain counters grouped
  by scenario. The cross-board table compares U280 DDR4 base with U55C HBM base.
  Both use the comparator stored in the snapshot's provenance directory.

All six images passed seven smoke and 219 sweep launches. The four U280
images ran on the same physical card. Both U280 base images share the same
kernel XO. Each U280 DDR4 base launch took more core cycles than its HBM
counterpart, with a median paired increase of 16.67%. The ILA variant
comparisons have a median paired difference of zero core cycles on all three
platform and memory combinations. The U280 HBM `read4` case with 65,536 words,
16,384 iterations and stride zero shows a repeatable difference across its
three seeds, with about 2.3% fewer core cycles in the ILA variant.

Each image ran at 100 MHz. All 1,314 sweep rows have a one-cycle
`drain_cycles - core_cycles` difference. This is the benchmark counter gap.
Direct controller service timing, AXI occupancy and transport attribution
require A/C capture data. The archive contains no A/C captures and the run
receipts leave the booking ID unspecified.
