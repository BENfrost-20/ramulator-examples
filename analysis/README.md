# Reproducible offline analysis

Run from the repository root with Python 3.8+ (standard library only):

```sh
python3 -m analysis.accuracy --store "$THESIS_STORE" --hw-run RUN_ID
python3 -m analysis.speedup --store "$THESIS_STORE" --plot
python3 -m analysis.compare_traces --ref-run REFERENCE_ID --cand-run CANDIDATE_ID
python3 -m analysis.compare_traces --ref-file reference.jsonl --cand-file candidate.csv
```

All commands accept `--store`, `--board`, `--memory`, `--out`, and
`--allow-in-repo`. Store defaults to `$THESIS_STORE` or `~/thesis-store`;
reports default to a UTC timestamp directory under the store's `reports/`.
Repository output is rejected unless explicitly allowed. No catalog writes occur.
Accuracy and speedup accept `--hw-run`, `--sim-run`, `--vcs-run`.
Explicit missing/excluded IDs fail clearly. Automatic pairing uses only
`hw_ref_id`; hardware builds use `build_id`. Multiple linked candidates produce
separate combinations, never an arbitrary latest-run choice. Unlinked runs are
not automatically paired. Filters apply to all catalog entries.

The loader reads catalog rows, manifests, case TSVs and result JSONL. TSVs take
precedence over catalog case rows; result rows are used when case metrics are
absent. Repeated case names are rejected rather than silently aggregated.
Traffic fields normalize `axi_reads/axi_writes` to `dram_reads/dram_writes`.
Accuracy reports raw core counters and traffic, with measurement caveats and
manifest paths. Counter alignment is never inferred: MDPI versus ILA errors
are arithmetic differences, not evidence of aligned accuracy. Aggregate MAE,
MAPE and maximum percentage error use paired cases with nonzero denominators;
failed cases are excluded. Missing values remain empty in CSV/TSV, null in JSON,
and N/A in Markdown/LaTeX. Speedup ratios use recorded timing blocks only.
Plotting is optional; missing matplotlib never prevents table generation.

Trace files use JSONL rows, CSV rows, a JSON row/list, or JSON `events` list.
Handshake rows contain `event` and `cycles_from_start`; identities use exact
`case`, `n`, `repetition`, `transaction_id`. Repeated events require distinct
transaction identities. Summaries can contain `ar_to_r`, `aw_w_to_b`,
`core_cycles`, `drain_cycles`. START/DONE/DRAIN can supply recorded counters.
No clock conversion, FIFO transaction inference, raw VCD parsing, or waveform
alignment is performed. Export VCD counters as summary JSON first. Run lookup
requires exactly one recognized trace artifact; use direct files otherwise.
Deltas are candidate minus reference; absent intervals stay null.

Generated JSON records the command and source provenance. Retain reports beside
the external store; do not commit generated experiment reports. Offline tests:

```sh
python3 -B -m unittest discover -s analysis/tests -v
./scripts/01_local_tests.sh
```
