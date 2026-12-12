# U250 DDR analysis, booking 101023

Seven acquisitions on hacc-legacy-01 passed the host oracle, sampler status
8 (ready and zero errors), complete AXI counts at both taps and the suite
decoder. All seven VCDs reproduce their CSVs across 2,048 samples. The dataset
contains 20 reads and 12 writes, all serial and single beat.

The local archive is under .fpga/hacc-results/booking-101023/u250-ddr.
Its SHA256 is
146e1290c4708d9a439eee7a2d0e817b58f0a4b06d0b27d250fb7c9251aa2568.

The replay uses the exact U250 prepared RTL recovered from Ferrandi and
checked against every hardware manifest. It uses the audited Ferrandi
Ramulator 2.1 revision 3fec8f1cbddf75f4005426fd206342096612d100.
The [simulation provenance](evidence/simulation-provenance.json) records the
RTL, library, executable, source and configuration fingerprints.

## End-to-end results

| Test | Hardware core | Simulated core | Hardware drain | Simulated drain | Core MAPE |
| --- | ---: | ---: | ---: | ---: | ---: |
| repeat | 135 | 135 | 136 | 136 | 0% |
| chase | 138 | 138 | 139 | 139 | 0% |
| stride | 135 | 135 | 136 | 136 | 0% |
| word-write | 102 | 102 | 103 | 103 | 0% |
| byte-write | 102 | 102 | 103 | 103 | 0% |
| mixed | 230 | 230 | 231 | 231 | 0% |
| read4 | 136 | 136 | 137 | 137 | 0% |

Both baseline and updated bridge profiles reproduce all core/drain counters,
checksums, guards and the 32 ordered transaction identities (direction,
address, write mask and counts). Each test's MAPE is computed from its one
captured launch. Aggregate core and drain MAPE over the seven tests are 0%.

Every read takes 30 A cycles and 27 C cycles. Every write takes 22 A cycles
from W to B and one C cycle from W to B. AW and W are accepted simultaneously
at A, while C accepts W one cycle after AW. Therefore AW-to-B takes two C
cycles. B records the AXI write response; completion in the DRAM cells is
unobservable here. The captured read4 case issues four serial reads.

Unlike booking 100939, the new repeat has no extra 20-cycle first-read delay.
Its core counter is 135 versus 155 in the previous U250 acquisition. The
ordinary tap A latencies otherwise agree. The seven current short captures
contain no isolated delay of that type, so this dataset cannot determine its
rate or cause.

## Clock alignment

The routed reports print A=9.999 ns and C=3.332 ns. Each pair of consecutive
markers advances by 255 A cycles and exactly 765 C cycles across all seven
captures. Their observed clock ratio is 1:3. Direct use of the printed
periods accumulates 0.765 ns offset error per marker interval and yields an
empty intersection of the marker observation bounds in these captures.

The analysis uses nominal 100 MHz A and 300 MHz C, consistent with the
native counters, for the ns conversion and the shared origin estimate.
The updated simulation bridge uses exactly 30,000 ninths of a picosecond
per C cycle, rather than the previous 29,988. Using 9.999 ns A and A/3 at C
would uniformly scale the reported intervals by 0.9999. The original decoded
JSONs and routed reports are preserved.

The marker changes observed at A are mapped to launch sample i-1. The native
marker packet maps to its first synchronizer observation at C by subtracting
two C cycles, as defined by the sampler. Marker pairs must have matching
levels, increasing order, the expected periods and anchors bracketing the
benchmark transactions.

The routed marker datapath is 0.124–0.292 ns. The model adds zero to one C
cycle of sampling phase wait, giving an observation-delay interval of
0.124–3.62533 ns. Each marker yields a clock-offset interval. Their
intersection maps the native C timestamps into the A timebase.

These are conditional alignment intervals from STA and the sampling model,
rather than statistical confidence intervals. They assume timely
synchronizer resolution and nominal clock rates. Additional metastability
cycles, jitter and unmodeled drift are outside these bounds.

The [marker evidence](evidence/marker-alignment.json) preserves all pairs,
offset bounds and the failed consistency check using the printed periods.

## Measured directional latency

The following bounds hold across all transactions of the specified type
under the marker model. Nominal-clock ns values are shown.

| Access / component | Hardware interval | Updated simulator |
| --- | ---: | ---: |
| Read AR, A to C | 86.79–90.29 ns | 90 ns |
| Read, AR to R within C | 90 ns (27 cycles) | 90 ns |
| Read R, C to A | 119.71–123.21 ns | 120 ns |
| Read AR to R at A | 300 ns (30 cycles) | 300 ns |
| Write AW, A to C | 126.79–130.29 ns | 130 ns |
| Write W, A to C | 130.12–133.63 ns | 133.33 ns |
| Write, W to B within C | 3.33 ns (one cycle) | 3.33 ns |
| Write B, C to A | 83.04–86.54 ns | 83.33 ns |
| Write AW/W to B at A | 220 ns (22 cycles) | 220 ns |

For an individual read, forward and return sum to 210 ns. For a W-to-B
write they sum to 216.67 ns. AW-to-B instead has 213.33 ns transport and
6.67 ns at C. The forward and return bounds share the same unknown offset,
so their errors are correlated and cancel in the corresponding sum. The
centers of the intervals are approximately 88.54/121.46 ns for reads and
131.87/84.79 ns for W-to-B writes.

The [per-transaction hardware table](evidence/hardware-transactions.tsv) and
[directional intervals](evidence/directional-latencies.tsv) retain the
native timestamps and each individual bound.

## MAPE and model update

MAPE is the mean of abs(simulation-hardware)/hardware, multiplied by 100.
Each launch has equal weight in the counter MAPE. Each transaction has
equal weight in the AXI interval MAPE.

| Metric | Baseline | Updated |
| --- | ---: | ---: |
| Core counters, seven cases | 0% | 0% |
| Drain counters, seven cases | 0% | 0% |
| A transaction intervals, 32 accesses | 0% | 0% |
| C transaction intervals, 32 accesses, nominal ns | 0.04% | 0% |
| Read forward, interval-center reference | 16.23% | 1.65% |
| Read return, interval-center reference | 11.80% | 1.20% |
| Write W forward, interval-center reference | 16.93% | 1.11% |
| Write B return, interval-center reference | 26.34% | 1.72% |

The baseline's small C interval error comes from its 3.332 ns C period.
Native C cycle counts are identical. Its symmetric nominal transport split
already reproduced the full transaction latency, but its directional
predictions lie outside the measured marker intervals. The updated
directional predictions all lie inside the respective intervals.

Directional MAPE against interval centers is descriptive: the exact
one-way value remains unknown. Conservative MAPE ranges allowed by the
marker intervals are:

| Direction | Baseline range | Updated range |
| --- | ---: | ---: |
| Read forward | 13.97–18.57% | 0–3.70% |
| Read return | 10.51–13.05% | 0–2.60% |
| Write W forward | 15.81–18.02% | 0–2.47% |
| Write B return | 23.78–29.00% | 0–3.71% |

The [machine-readable metrics](evidence/metrics.json),
[cycle comparison](evidence/cycle-comparison.tsv) and
[transaction comparison](evidence/transaction-comparison.tsv) include both
profiles. Return values are counted once per transaction, using AR for reads
and W for writes.

### Updated configuration

The effective device model remains the resolved DDR4-2400 profile with the
empirical ClosedCAP(1) policy. The read pipeline (17 C cycles), posted B
(one C cycle), AW/W spacing and data width remain supported by the new
captures. This dataset provides no basis for changing DRAM device timings,
the row policy, refresh parameters or address mapping.

The updated [bridge configuration](u250-ddr/bridge.json) changes the C
period and transport split. Its nominal scheduled values precede edge
quantization, so the simulator trace contains the effective handshake delays
shown in the directional table.

| Bridge parameter | Baseline | Updated |
| --- | ---: | ---: |
| C period | 3.332 ns | 10/3 ns |
| Read forward / return, scheduled | 101.75 / 101.75 ns | 90 / 113.5 ns |
| Read total scheduled transport | 203.5 ns | 203.5 ns |
| Write W forward / return, scheduled | 106.5 / 106.5 ns | 133.33333 / 79.66667 ns |
| Write total scheduled transport | 213 ns | 213 ns |

The choice of scheduled split places the resulting discrete handshake
times inside the marker bounds while preserving the previous total
scheduled transport. The repeat and word-write observations provide the
read and write calibration points. The other five tests also reproduce
both totals and directional bounds. There is one acquisition per test,
with very short serial traffic, so these results do not establish accuracy
under sustained load, multiple outstanding requests or across many refresh
phases.

This U250 result differs from the HBM split measured in booking 100939.
Read transport is approximately 89/121 ns on this U250 DDR path versus
roughly 45/75 ns on those HBM paths. Write channels have their own split.

## Reproduce

From the repository root, with the archived captures and exact U250 RTL
available locally:

```bash
python3 -B validation/hacc-101023/analyze.py

toolchains="$HOME/Documents/HPC_25_26/thesis/toolchains"
python3 -B validation/hacc-101023/replay.py \
  --prefix "$toolchains/ramulator-2.1-macos-arm64" \
  --verilator "$toolchains/verilator-5.30.3-macos-arm64/bin/verilator" \
  --rtl .fpga/sim-101023/rtl-u250 \
  --work .fpga/sim-101023/native

python3 -B validation/hacc-101023/compare.py
```

The exact RTL source was recovered from
/data2/home/pelorosso/ramcal-u250-rearm.16zM8CnG/prepared-u250-ddr/rtl
on Ferrandi. The runner rejects RTL whose hashes differ from the hardware
manifest and audits the pinned installed Ramulator library before replay.
The JSON bridge file generates the numeric [AXI bridge input](u250-ddr/axi.bridge).
The [Ramulator YAML](u250-ddr/ramulator.yaml) and [seven-case matrix](u250-ddr/suite.cases)
complete the inputs. The prior numeric profile is preserved in
[u250-ddr/baseline.bridge](u250-ddr/baseline.bridge).
