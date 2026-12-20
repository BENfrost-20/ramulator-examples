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
