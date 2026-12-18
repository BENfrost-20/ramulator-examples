# Experiment ledger

These Git-tracked TSV tables summarize external experiments for review on GitHub.
Raw artifacts and the rebuildable SQLite index belong in `$THESIS_STORE`
(default `$HOME/thesis-store`), outside this repository.

Use Python 3.9+ and `scripts/catalog.py` from the repository root:

```sh
./scripts/catalog.py init
./scripts/catalog.py register "$THESIS_STORE/builds/example" --kind builds
./scripts/catalog.py sync
./scripts/catalog.py verify "$THESIS_STORE/builds/example"
./scripts/catalog.py list --kind builds
./scripts/catalog.py query --sql 'SELECT build_id, timing_ok FROM builds'
```

The four kinds are `builds`, `hw_runs`, `sim_runs`, and `vendor_sims`.
Create an entry at `<store>/<kind>/<entry_id>/` with a flat `manifest.json`:
the kind-specific ID (`build_id`, `hw_run_id`, `sim_run_id`, or `vendor_sim_id`)
must match the directory name, and `date_utc` must be a nonempty UTC timestamp
string (use ISO 8601 consistently for chronological sorting). Other metadata
uses the corresponding ledger header names and may be omitted/null.
The manifest is authoritative; the catalog does not infer scientific results.

Registration inventories every file except `artifacts.tsv` itself and records
its role, size, and SHA256. `local_state`, `artifacts_count`, and `store_rel_path`
are derived: `local` means every indexed artifact is present, `partial` means
some are remote, and `remote` means none are present. Paths are store-relative;
no raw artifacts are copied into Git. Missing previously indexed files retain
their identities with `present_local=0`. Remote/unfetched rows may also be
supplied in `artifacts.tsv` with their known size and hash.

Optional `case_metrics.tsv` uses columns `case_name`, `status`, `core_cycles`,
`drain_cycles`, `dram_reads`, `dram_writes`, `mape`, and `extra_json` (a JSON
object). Otherwise `summary.csv` in the execution runner's format is ingested,
mapping `test_name`, `total_sim_cycles`, `dram_read_reqs`, and `dram_write_reqs`.
Additional columns are retained in `extra_json`; missing metrics remain null.

## Execution timing

Timing values are seconds, supplied either as top-level manifest keys or in a
`timing` object; top-level keys take precedence, including explicit nulls.
All ledgers include `total_time_s`. Builds also include `hls_time_s`,
`impl_time_s`, and integer `jobs`; hardware runs include `exec_time_s`;
simulation and vendor-simulation runs include `build_time_s`, `exec_time_s`,
and `jobs`. Missing values remain null (empty TSV cells), not zero.
`phases_s` (top-level or nested under `timing`) is stored as deterministic `timing_phases_json` in
SQLite only. Per-case `wall_time_s`, `build_time_s`, and `exec_time_s` from
either metrics input format are first-class REAL columns in SQLite.
Compare matching workloads and timing scopes for speedup analysis, recording
parallelism via `jobs`; do not mix execution-only and total elapsed times.
Run `sync` to rebuild an older catalog schema from the source manifests.

`verify` checks only files marked local; run it before registration when auditing
existing hashes, since registration intentionally refreshes hashes from disk.
`sync` rebuilds all catalog tables from manifests and inventories and rewrites
the four ledgers sorted by `(date_utc, entry_id)`. Review those diffs before
committing. Do not register or sync entries still being written by active runs.
`--store PATH` and `--ledger-dir PATH` override locations, before or after a
subcommand. Queries use a read-only database connection.
