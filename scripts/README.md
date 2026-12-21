# Calibration entrypoint

`03_run_calibration.sh` runs the complete prepared accelerator under Verilator
with verified Ramulator2 and the canonical calibrated HBM or DDR profile.

```bash
./scripts/03_run_calibration.sh --board xcu280 --memory hbm \
  --prepared /path/to/prepared-1/rtl --no-vcd
```

The default matrix is `matrices/calibration_matrix.json`; compatible cases share
one simulator build. Use `--cases memory_benchmark_repeat` for a single smoke.
See [profiles](profiles/README.md) for YAML/XML provenance and
[the harness](verilator_ramulator/README.md) for timing/functional semantics.
`--dry-run`, `--detach --session NAME`, overrides `--config`/`--calibration`,
`--period-ns`, `--jobs`, VCD controls, tags, hardware references and store/scratch
options remain available. No compiler simulation or installed compiler preset
is used by calibration. The HLS, FPGA-build and VCS entrypoints are separate
workflows and keep their own toolchain/options.

Run `./scripts/01_local_tests.sh` for offline regression checks; tests isolate
machine-local environment configuration and include native C++17 model checks.

### Promote a completed Vivado scratch build

```bash
./scripts/04_build_fpga.sh --board xcu280 --memory hbm --case memory_benchmark \
  --promote-scratch "$WORK_ROOT/vivado/<original-build-id>"
```

This foreground-only mode requires `out/prepared-1` and `linked`. It does not
run HLS, prepare, package or link. It always checks routed timing/DRC/route via
`check_link_reports.py`; this may invoke vendor inspection tools but never reruns
implementation. An existing bundle is checked for safe tar members, complete
SHA256SUMS coverage and matching board/memory/case (and ILA variant). If absent,
the bundle is exported into scratch after report verification, then checked.
Use `--ila` for instrumented bundles. Normal pin checks remain enabled.

Promotion uses the same store finalization and catalog registration as a normal
build, with a new microsecond-resolution timestamped ID and
`promoted_from_scratch` provenance. Existing entries are never overwritten.
Registration defaults to `--no-ledger`; `--update-ledger` opts in.
`--dry-run` validates scratch and any existing bundle without writing or invoking
tools. No installed platform is required for this mode. `--detach`, `--session`,
`--extra-args` and `--fix-adapter-log2` are rejected because no generation occurs.

The original 20261220_121438 U280 export failed with
`The memory benchmark bundle requires checked routed implementation reports`:
the logged sequence went directly from link to bundle. Keep the report-check
phase before export, including when recovering a completed scratch build.

## Single-ILA hardware calibration

Use [the single-ILA suite guide](../fpga/calibration/benchmark/ila_single/README.md)
for the complete build, capture and directional extraction procedure.

```bash
# On ferrandi-1, in the clean server checkout with its verified toolchain loaded:
export WORK_ROOT="$WORKSPACE_ROOT/work"
export THESIS_STORE="$WORKSPACE_ROOT/thesis-store"
bash scripts/04_build_fpga.sh --board xcu280 --memory hbm \
  --case memory_benchmark --ila --no-tmux
# Record the printed build ID. On the Mac (remotes.env supplies Ferrandi paths):
BUILD_ID='replace-with-printed-build-id'
bash scripts/pull_store.sh --entry "builds/$BUILD_ID" --full --verify
python3 -B scripts/catalog.py verify "$HOME/thesis-store/builds/$BUILD_ID"
bash scripts/hacc_run.sh stage --build "$BUILD_ID"
BOOKING='replace-with-valid-booking'
bash scripts/hacc_run.sh ila --build "$BUILD_ID" --node hacc-legacy-01 \
  --booking "$BOOKING" --skip-stage --no-ledger
# Optional capture subset: add --cases repeat,word-write,byte-write.
# Record the printed run/store entry, then decode locally:
HW_RUN_ID='replace-with-collected-run-id'
python3 -B scripts/catalog.py verify "$HOME/thesis-store/hw_runs/$HW_RUN_ID"
python3 -B scripts/extract_ila.py "$HOME/thesis-store/hw_runs/$HW_RUN_ID" \
  --profile scripts/profiles/hbm/calibration.xml \
  --output "$HOME/thesis-store/derived/$HW_RUN_ID"
```

`--ila` maps only to `fpga/run.py link --ila-single`; there is no IP-cache reuse
for the instrumented link. Other target pairs are xcu55c/hbm, xcu280/ddr and
xcu250/ddr. U280 DDR requires the verified `boards-u280-ddr.json` FPGA profile.
The FPGA platform may be supplied by `--platform` or its board environment
variable. Stage uses the configured build node; capture uses the reserved FPGA
node. Capture defaults to all seven modes and supports `--cases`, plus
`--vivado-bin`, `--hw-server`, `--hw-device` and `--xvc-device` (or corresponding
`HACC_*` environment variables). Raw data is retained on capture failure.
The capture entry is registered without ledger changes with `--no-ledger`.

Extraction produces per-transaction L_A/L_C and Tap C local write-ack intervals,
marker-aligned directional bounds, XML profile residuals and hashed provenance.
The HBM profile ID is `hbm-native-100939`; DDR selects the existing DDR profile.
It refuses invalid C captures, ambiguous alignment and incomplete transactions.
Neither calibration XML nor Ramulator YAML is changed. Ordinary FPGA builds,
`hacc_run.sh run`, Verilator/Ramulator and VCS keep their existing entrypoints.
