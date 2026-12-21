# Reproducible offline analysis

Run from the repository root with Python 3.8+ (standard library only).
Accuracy and speedup generate **no plots** and require no plotting dependencies.

```sh
python3 -B -m analysis.accuracy --store "$THESIS_STORE" --hw-run HW_ID --sim-run SIM_ID --vcs-run VCS_ID
python3 -B -m analysis.speedup --store "$THESIS_STORE" --hw-run HW_ID --sim-run SIM_ID --vcs-run VCS_ID
```

Direct invocation from the repository root also works:

```sh
python3 -B analysis/speedup.py --store "$THESIS_STORE" --hw-run HW_ID --sim-run SIM_ID --vcs-run VCS_ID
python3 -B analysis/accuracy.py --store "$THESIS_STORE" --hw-run HW_ID --sim-run SIM_ID --vcs-run VCS_ID
```

## Selection, validation and multiple targets

Both commands accept `--store`, `--board`, `--memory`, `--out`, and
`--allow-in-repo`. Store defaults to `$THESIS_STORE` or `~/thesis-store`;
output defaults to a new UTC timestamp directory under its `reports/` directory.
The catalog is opened read-only. Source manifests and metrics are never modified.
Explicit missing/excluded IDs fail clearly. Automatic pairing uses `hw_ref_id`;
hardware builds use `build_id`. Unlinked runs are not automatically paired.
Explicit selections with null links remain supported, including historical
seven-mode runs. Null links, missing metadata and failed cases produce warnings
on stderr and in the JSON summary. Explicit parameter, clock or memory
disagreements fail unless `--allow-mismatch` is provided. An override is recorded;
it does not make incompatible measurements equivalent.

Repeat run selectors for multiple targets. Multi-target explicit selections are
partitioned by board/memory and linked HW identity rather than crossed between
targets. Multiple candidates within one target produce separate comparisons.

```sh
python3 -B -m analysis.speedup --store "$THESIS_STORE" \
  --hw-run HW_HBM --sim-run SIM_HBM --vcs-run VCS_HBM \
  --hw-run HW_DDR --sim-run SIM_DDR --vcs-run VCS_DDR --out /external/comparison
```

Alternatively merge self-contained schema-version-2 summaries, without the store:

```sh
python3 -B -m analysis.accuracy --reports /external/hbm/accuracy_summary.json /external/ddr/accuracy_summary.json --out /external/combined
python3 -B -m analysis.speedup --reports /external/reports-folder --out /external/combined
```

Directories are searched recursively for the requested report type. Overlapping
input paths are deduplicated; conflicting observations fail. `--reports` cannot
be combined with run selections. Board/memory filters also apply to imported
rows. Summaries from older versions lack the complete records needed for a
lossless merge: regenerate them first. Import retains validation warnings and
decisions; it does not revalidate source manifests or reapply timing fallbacks.
Speedup summaries also retain `case_records` for lossless per-case merging.
Older summaries without this field retain their run-level data, but warn that
per-case tables require regeneration from the source store.

## Data contracts

The loader reads catalog rows, manifests, case TSVs and result JSONL. TSVs take
precedence over catalog case rows; result rows are used when case metrics are
absent. Repeated case names are rejected. AXI transactions (`axi_reads`,
`axi_writes`), accepted DRAM requests (`dram_reads`, `dram_writes`) and logical
accesses are **not interchangeable**. Missing traffic counters stay missing.
Explicit failed status, nonpositive functional status or nonzero exit codes
exclude measurements; missing status is warned about, not assumed verified.

Accuracy compares raw `core_cycles` for Sim-HW, Sim-VCS and VCS-HW. For candidate
`x` and reference `y`, absolute error is `abs(x-y)` and signed percentage error is
`100*(x-y)/y`. MAE includes all numeric pairs, including `y=0`. MAPE, maximum
absolute percentage error and mean signed bias use only `y != 0`. Counts and
coverage `n/N` are separate for absolute and percentage metrics. Failed/missing
cases remain visible in the union of observed case names and in denominators.
Aggregates are available both globally and per comparison. No counter alignment,
clock conversion or traffic-error inference is performed.

Speedup uses recorded timing blocks (top-level fields take precedence, as in the
catalog). Ratios are numerator/Ramulator: a value above one means Ramulator
takes less wall time. Total means recorded workflow wall time, not necessarily
the sum of phases. FPGA HLS includes generation, preparation and packaging.
VCS execution and simulation timing are producer aliases. HW execution is host
wall time including programming/transfers/checks, not kernel-only time.

Per-case speedup reads `exec_time_s` from the normalized case metrics for HW,
Ramulator and VCS, independently of the manifest timing blocks. It never divides
or distributes a run total over cases and never substitutes another timing field
for a missing `exec_time_s`. Per-case ratios are VCS/Ram, HW/Ram and VCS/HW.
Individual ratios use available valid pairs. Each comparison has a `Total` row
using only cases with valid execution times in **all three** sources; its ratios
are ratios of sums, not means of case ratios. Zero execution times are preserved,
but zero denominators produce null ratios. No common valid cases produces null
totals, not synthetic zeros. Counts, states and exclusions remain in machine data.
These are per-case process timings, not inferred device-only kernel runtimes.

Promotion durations belong to `promotion_timing`, never to original build
`timing`. Historical promotion-only timing blocks are rejected as build evidence.
By default a promoted build without valid original timing has no build total.
Only `analysis.speedup --use-wall-seconds-fallback` opts into summing the four
recorded `wall_seconds` phases (generate/prepare/package/link), requiring all four
to be present. This is a phase sum, not a reconstructed end-to-end wall time;
the fallback is marked in machine records, warnings, summary and table labels.
No historical manifests are repaired or rewritten.

## Output

Each command writes CSV/TSV with full numeric precision, source/run identifiers,
separate traffic counters where applicable, explicit inclusion/exclusion fields,
and machine provenance. Missing values are empty cells, or JSON null. Summary
JSON contains full records, statistics/definitions, warnings, command and the
complete inventory of files generated by that report, including the summary.
Unrelated or stale files in an existing output directory are not inventoried.
Speedup writes separate machine datasets: `speedup.csv`/`.tsv` for run-level
setup/totals and `speedup_cases.csv`/`.tsv` for case execution, including `Total`.

Markdown and LaTeX contain only compact English tables, no raw JSON or absolute
paths. Missing values are shown as an em dash. Display rounding does not change
machine data. Times below one second have three decimals; larger times have two
decimals and comma thousands separators. Ratios have one decimal and an `x`
suffix in Markdown or `$\times$` in LaTeX. Case labels lose the
`memory_benchmark_` prefix only when all cases share it; machine names stay intact.
Speedup has a per-case execution/ratios table and a separate one-time setup and
end-to-end ratios table (VCS/Ram and FPGA+HW/Ram). HW setup is the separately
recorded host build time, not the residual of total minus execution.
Accuracy has core cycles/signed errors with Bias, MAPE, maximum absolute error,
MAE and coverage rows, plus a separate traffic table in long source format.
Multi-target tables add a Target column; consecutive target labels are suppressed
in LaTeX and groups are separated with `\addlinespace`. Single-target case tables
omit Target. Multiple comparisons of the same target receive a compact Run key.

LaTeX is split into **one independent tabular per file**:

- `speedup_cases.tex`: execution time and speedup grouped headers, plus Total.
- `speedup_setup.tex`: one-time costs and end-to-end speedup grouped headers.
- `accuracy_cycles.tex`: core cycles and percentage errors with summary rows.
- `accuracy_traffic.tex`: separate AXI and DRAM grouped counters.

Each file is ready for its own `\input{...}` in an external table environment.
The parent document must load `\usepackage{booktabs}` and provide its own caption.
There are no internal title rows, table floats or resizing commands. Only grouped
column headings use centered `\multicolumn` cells and `\cmidrule(lr)`.
Text columns are left-aligned and numeric columns right-aligned.
The former combined `speedup.tex` and `accuracy.tex` are no longer generated;
existing old files are not deleted. Markdown retains two readable table sections.

## Trace comparison (separate workflow)

```sh
python3 -B -m analysis.compare_traces --store "$THESIS_STORE" --ref-run REFERENCE_ID --cand-run CANDIDATE_ID
python3 -B -m analysis.compare_traces --ref-file reference.jsonl --cand-file candidate.csv
```

This command is not part of accuracy aggregation. It reads JSONL/CSV or JSON
events/summary rows, keyed by exact `case`, `n`, `repetition`, `transaction_id`.
It compares AR-to-R, AW/W-to-B, core and drain intervals when available. Run
lookup requires one recognized trace artifact; use explicit files otherwise.
No raw VCD parsing, FIFO transaction inference or waveform alignment occurs.
Outputs are `trace_diff.json` and `trace_diff.md`.

## Local verification

```sh
python3 -B -m unittest discover -s analysis/tests -v
python3 -B -m unittest discover -s scripts/tests -p test_build_fpga.py -v
```

These tests use temporary synthetic stores and mocked vendor commands. They do
not launch FPGA builds or contact Ferrandi/HACC. Keep generated reports beside
the external store; do not commit experiment artifacts.
