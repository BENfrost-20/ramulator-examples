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
