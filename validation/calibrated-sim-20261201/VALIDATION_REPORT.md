# HACC latency calibration · 1 December 2026

## Scope and reproducibility

This campaign uses the exact Bambu-generated kernel RTL and wrappers from the
three ILA deployments. All five prepared RTL hashes per target were matched
against the deployment manifests. The two U280 targets share the RTL and use
different bridge and memory profiles. The archived HLS revision is
`622610fd517e38cd1fb7a47f1dfc3314314a1778` with `I386_CLANG13`. The time-model
runs execute this RTL in Verilator through a dedicated AXI testbench and reuse
the repository's `fpga/host/ramulator_timing.hpp` (External frontend, fractional
DRAM-clock advance and read callback, as in the MDPI design). The stock
MDPI testbench lacks these independent AXI taps and HACC wrapper counters.
The campaign reuses generated HLS RTL without rerunning HLS or producing a bitstream.

Ramulator 2.1 was built from an unmodified git archive of
`3fec8f1cbddf75f4005426fd206342096612d100`. The macOS build passes
`-fms-extensions -DFMT_CONSTEVAL=` to Apple Clang 21 for source compatibility.
CMake used fmt 10.2.1 (`e69e5f977d458f2650bb346dadf2ad30c5320281`) and yaml-cpp
0.9.0 (`56e3bb550c91fd7005566f19c079cb7a503223cf`). The
[receipt](evidence/ramulator-receipt.json), [toolchain banners](evidence/toolchain.log)
and [campaign provenance](evidence/runs/provenance.json) record the library,
input CSVs, simulator and RTL hashes. All changes to the memory model are YAML
settings. Hardware archives, FPGA build sources and PandA-bambu CI were
preserved.

## Hardware audit

- The committed ILA archive contains 48 captures and 260 transactions. Both
  snapshots and the published analysis passed the archive SHA256 check. The
  27 short launches from booking 99877 (144 transactions) are the comparison
  set. The earlier 21 launches were audited through the existing analysis and
  are outside the matched set. The local campaign directory, archive index,
  Downloads and project files contained no deep archive. The HBM page
  threshold and board-specific refresh distribution therefore remain
  undetermined.
- The complete sweep has 1,314 passing hardware launches, 219 per image for
  both `base` and `ila` on each target. Sweep results use both variants in the
  tables and `base` in the summary plots. The seven modes, every recorded
  allocation/stride/count/seed and the logged buffer addresses were used.
- Testbench comparisons use the same checksum, expected full memory image and
  256-byte canaries, AXI counts, and the hardware wrapper's `core_cycles` and
  `drain_cycles`. Per-transaction comparisons also check address and WSTRB at
  both taps. The short `read4` captures qualify for pairing because the recorded
  peak outstanding depth was one at both taps.

## Calibrated parameters

| Target | Kernel / controller | DRAM YAML | A↔C read / write (kernel cycles) | Fixed read pipeline at C | Posted B at C | Write spacing at A / C |
|---|---|---|---:|---:|---:|---:|
| U280 HBM | 100 / 450 MHz | [HBM2_2Gbps, open, RoBaRaCoCh](profiles/u280_hbm.yaml) | 12.00 / 11.60 | 46 C cycles | 13 C cycles | 3 A ticks / 22 C ticks |
| U280 DDR4 | 100 / ~300 MHz | [XCI DDR4-2400, ClosedCAP 1, RoBaRaCoCh](profiles/u280_ddr4.yaml) | 20.35 / 21.30 | 17 C cycles | 1 C cycle | 0 A ticks / 1 C tick |
| U55C HBM | 100 / 450 MHz | [HBM2_2Gbps, open, RoBaRaCoCh](profiles/u55c_hbm.yaml) | 12.00 / 11.60 | 46 C cycles | 13 C cycles | 3 A ticks / 23 C ticks |

- **Clocks and transport.** Tap A uses 10 ns. Tap C uses exactly 20/9 ns for
  HBM and the archived 3.332 ns for DDR4. Ramulator advances from its own YAML
  `tCK` (1.000 ns HBM, 0.833 ns DDR4) independently of both AXI clocks. The
  bridge's input transport is the sum of its nominal request and return
  segments before controller and kernel edge quantization. It is fit to
  the serial ILA A−C observations with the simulated edge delays included.
  The observed HBM/DDR write A−C components are about 12.11/21.67
  kernel cycles after quantization.
- **Read pipeline.** Short repeat runs expose a steady raw simulation
  `L_C` of 8 HBM ticks and 10 DDR ticks. The bridge adds 46 or 17 C ticks
  to reproduce the respective 54- and 27-tick medians. See the [fit runs](evidence/calibration-fit/read-pipeline-fit.tsv). These are fitted
  constant residues for the wrapped model. The pipeline is independent of
  row, bank, refresh and turnaround, and its magnitude does not identify a
  particular internal AMD pipeline. The annotated timing fields keep the
  preset memory timings and the FPGA residual separate.
- **Mapping and policy.** The HBM YAML uses the repository's existing one
  modeled channel/two-pseudochannel reference and its standard mapper.
  Open-page is consistent with the short-stride locality effect. DDR4 keeps
  the archived XCI-based 2400 MT/s timing, geometry and refresh values, with
  `ClosedCAP` cap 1 as an empirical flat-locality model. The flat AXI
  trace alone cannot identify the vendor row policy. The DDR4 XCI's own
  auto-precharge setting and the vendor's exact address decode are separate
  from this modeling choice.
- **Writes.** A write enters Ramulator once the virtual controller accepts
  its address and data; the model returns B one or 13 controller ticks after
  W admission as measured. B validates posted acceptance and is independent
  of eventual DRAM write commit. WREADY and the AW-to-W gaps use the short
  traces. The HBM A−C write intervals remain descriptive because of observed
  W-channel backpressure. Byte masks are applied to the functional slab and
  checked at both tap widths. Internal ECC read-modify-write is unobservable
  from these captures.
- **Direction split.** The default allocates 50/50 of nominal A↔C delay.
  Separate experiments use 25/75 and 75/25 with an identical configured sum.
  The simulated axes share time. The hardware ILA clocks have no qualified
  common origin, so the one-way values in simulator logs are assumptions.
  All 27 serial cases retain `drain_cycles - core_cycles = 1`. The DDR4
  short cases are invariant across splits. HBM changes by at most one
  kernel cycle per launch, one kernel cycle per transaction at A, and
  one native cycle at C. The split preserves scheduled transport before
  clock edges are applied. Clock quantization and DRAM phase account for
  the remaining cycle-level sensitivity.

## Results

The functional oracle, wrapper counters, and AXI traffic checks passed for
all 27 short cases and all 1,314 sweep launches in the calibrated campaign.
The reconstructed baseline also completed all cases. Transaction matching
checked the address and enabled byte lanes at both taps. All 29 existing
validation unit tests passed.

### Short matched cases

Values below are **hardware → simulation medians in cycles**. Tap C uses each
controller's own clock. A−C is expressed in 100 MHz kernel cycles.

| Target | Case | Tap A (kernel) | Tap C (native) | A−C (kernel equivalent) |
|---|---|---:|---:|---:|
| U280 HBM / U55C HBM | repeat | 24 → 24 | 54 → 54 | 12.00 → 12.00 |
| U280 HBM / U55C HBM | stride 64 KiB | 28 → 27 | 68 → 66 | 12.89 → 12.33 |
| U280 DDR4 | repeat / stride 64 KiB | 30 → 30 | 27 → 27 | 21.00 → 21.00 |
| U280 HBM / U55C HBM | word / byte write | 15 → 15 | 13 → 13 | 12.11 → 12.11 |
| U280 DDR4 | word / byte write | 22 → 22 | 1 → 1 | 21.67 → 21.67 |

HBM's locality step is +14 native cycles on HACC and +12 in simulation.
DDR4 is flat at 27 cycles in both medians, with an observed 58-cycle DDR4
outlier on the first small-stride read. The simulated model captures the
median reversal on U280: DDR4 has the smaller Tap C component after
conversion to kernel cycles and the larger end-to-end Tap A cost. For
HBM writes, the figure shows descriptive intervals that include the
measured W-channel backpressure.

### Full sweep

| Target | Signed median error, base | MAPE, base | MAPE, ILA | Baseline MAPE, base | Base launches within ±5% |
|---|---:|---:|---:|---:|---:|
| U280 HBM | −0.00% | 0.70% | 0.51% | 82.14% | 212 / 219 |
| U280 DDR4 | −2.18% | 2.27% | 2.28% | 83.75% | 217 / 219 |
| U55C HBM | −0.01% | 1.63% | 1.67% | 82.36% | 173 / 219 |

All calibrated base runs are within ±10%. Across base U280 launches, the
paired median DDR4 penalty is **+16.67% on HACC and +16.66% in simulation**.
The write-only median is **+25.81% on HACC and +20.00% in simulation**.
The short posted-B test matches exactly at both taps, while the DDR4
long-write sweep remains about 4.6% low. The sweep has no controller-facing
trace for those writes, so the extra latency cannot be attributed uniquely
to admission, return, or interaction with clock phase.

For the longest base `read4` set, U55C measures 32.39 kernel cycles/access
and U280 HBM 30.14. Both simulated medians are 30.00. The U55C base
`read4` median signed error is −7.33%. The shared HBM map and fixed
transport reproduce the short medians and leave this board difference
unexplained. The U280 HBM base `mixed` median is −3.14%, consistent with
a missing read/write interaction in this model, with vendor turnaround,
queue history and refresh as unseparated hypotheses. Short traces and the
per-launch sweep counters alone cannot distinguish them.

The ILA captures used to set bridge terms are a calibration comparison. The
independent, larger hardware sweep tests end-to-end accuracy. Each simulated
launch starts from a fresh controller state and deterministic clock phase.
The raw long-sweep results validate only the wrapper counters. Hardware
refresh phase, clock residuals, controller state, or internal bank/row
commands are unavailable per launch.

The baseline reuses the older archived HBM2 profile and the DDR4 XCI open-row
profile through the same Verilator testbench with zero programmed bridge
transport and zero calibrated read residue. It is a reconstructed
pre-calibration reference. It combines changes to the wrapper timing and
DDR4 row policy.

### Tables

- [Latency metrics](evidence/analysis/latency-metrics.tsv) by target, short case, transaction direction, metric, profile and qualification. Reports p10/median/p90/max in cycles, paired absolute errors, signed median percent error, MAPE and Wasserstein distance. The corresponding ns conversions are supplementary columns.
- [Core-cycle metrics](evidence/analysis/cycle-metrics.tsv) by target, case or mode, hardware image and model. The same quantiles and errors use core cycles per logical access. Mixed uses read + write as its denominator and read4 uses four accesses per iteration.
- [Per-target cycle metrics](evidence/analysis/cycle-metrics-by-target.tsv), [matched cycles](evidence/analysis/matched-cycles.tsv), [matched transactions](evidence/analysis/matched-transactions.tsv), [simulated traces in the ILA TSV schema](evidence/analysis/sim-transazioni.tsv), [serial split sensitivity](evidence/analysis/serial-split-sensitivity.tsv), [U280 DDR4/HBM gap](evidence/analysis/sweep-u280-gap.tsv).
- Wasserstein is computed on the sorted empirical samples of equal size in the native unit of each metric. MAPE and signed percent error use the hardware sample as the denominator, dropping zero denominators into a separately counted sample total. No median shifts are applied during comparison.

### Figures

All PNGs are 300 dpi. All PDFs are vector plots. The axes use 100 MHz kernel cycles for Tap A and equivalent kernel cycles for A−C. Tap C plots use native controller cycles. The stacked breakdown expresses both terms in kernel cycles so the components can be added.

| Plot | PNG | PDF |
|---|---|---|
| U280 HBM Tap A, Tap C and A−C distributions | [A](evidence/analysis/figures/u280_hbm-L_A.png) · [C](evidence/analysis/figures/u280_hbm-L_C.png) · [A−C](evidence/analysis/figures/u280_hbm-A_minus_C.png) | [A](evidence/analysis/figures/u280_hbm-L_A.pdf) · [C](evidence/analysis/figures/u280_hbm-L_C.pdf) · [A−C](evidence/analysis/figures/u280_hbm-A_minus_C.pdf) |
| U280 DDR4 Tap A, Tap C and A−C distributions | [A](evidence/analysis/figures/u280_ddr4-L_A.png) · [C](evidence/analysis/figures/u280_ddr4-L_C.png) · [A−C](evidence/analysis/figures/u280_ddr4-A_minus_C.png) | [A](evidence/analysis/figures/u280_ddr4-L_A.pdf) · [C](evidence/analysis/figures/u280_ddr4-L_C.pdf) · [A−C](evidence/analysis/figures/u280_ddr4-A_minus_C.pdf) |
| U55C HBM Tap A, Tap C and A−C distributions | [A](evidence/analysis/figures/u55c_hbm-L_A.png) · [C](evidence/analysis/figures/u55c_hbm-L_C.png) · [A−C](evidence/analysis/figures/u55c_hbm-A_minus_C.png) | [A](evidence/analysis/figures/u55c_hbm-L_A.pdf) · [C](evidence/analysis/figures/u55c_hbm-L_C.pdf) · [A−C](evidence/analysis/figures/u55c_hbm-A_minus_C.pdf) |
| U280 latency decomposition | [PNG](evidence/analysis/figures/u280-latency-decomposition.png) | [PDF](evidence/analysis/figures/u280-latency-decomposition.pdf) |
| Full sweep scatter by board | [PNG](evidence/analysis/figures/sweep-paired-scatter.png) | [PDF](evidence/analysis/figures/sweep-paired-scatter.pdf) |
| Sweep relative error and baseline | [PNG](evidence/analysis/figures/sweep-relative-error.png) | [PDF](evidence/analysis/figures/sweep-relative-error.pdf) |
| U280 DDR4/HBM end-to-end gap | [PNG](evidence/analysis/figures/sweep-u280-ddr4-vs-hbm.png) | [PDF](evidence/analysis/figures/sweep-u280-ddr4-vs-hbm.pdf) |
| Repeat vs stride locality at Tap C | [PNG](evidence/analysis/figures/locality-repeat-stride.png) | [PDF](evidence/analysis/figures/locality-repeat-stride.pdf) |
| Word vs byte write | [PNG](evidence/analysis/figures/word-write-vs-byte-write.png) | [PDF](evidence/analysis/figures/word-write-vs-byte-write.pdf) |

### Reproduce

Run from the root of `ramulator-examples` with a pinned Ramulator 2.1 installation
and receipt, Verilator, a C++20 compiler and Python 3.10+ with NumPy and
Matplotlib 3.6+. The runner reads the [published sweeps](../../fpga/calibration/results/ramcal-20261130-20261130T083136Z/) and
uses the [committed ILA archive](../../fpga/calibration/results/ila-ac-20261130/)
for the short cases. Use `--hacc` to supply the original acquisition directory. The scripts write to the specified result directories.

```bash
campaign="$PWD/validation/calibrated-sim-20261201"
work=$(mktemp -d)
python3 -B "$campaign/run_campaign.py" \
  --repo "$PWD" --prefix "$RAMULATOR2_DIR" \
  --receipt "$RAMULATOR2_DIR/ramulator-receipt.json" \
  --work "$work/build" --output "$work/runs"
python3 -B "$campaign/plot_validation.py" \
  --hardware-transactions fpga/calibration/results/ila-ac-20261130/analysis/transazioni.tsv \
  --runs "$work/runs" --output "$work/analysis"
```

[Bridge parameters](bridge.json), [AXI timing bridge](axi_bridge.hpp),
[Verilator testbench](bench.cpp), [campaign runner](run_campaign.py),
[plotter](plot_validation.py), [verified Bambu RTL](rtl/) and
[Ramulator YAML](profiles/) are isolated under this experiment. Existing
`fpga/functional.py`, Bambu MDPI and Ramulator 2.1 retain their previous
interfaces.
