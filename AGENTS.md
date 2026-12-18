# Repository working conventions


## Language and scope
- Write all new code comments, documentation, script messages, and Git commit messages in English.
- Conversation with the user may use Italian.
- This repository contains active code, tests, configurations, minimal golden references, and Git-tracked summary tables in `ledger/`. Historical campaigns and promoted results belong outside this repo (`$THESIS_STORE`, default `$HOME/thesis-store`). Do not commit raw run directories, VCDs, or ad-hoc reports here.
- `ledger/` contains reviewable summary tables generated from the external artifact catalog. `analysis/` contains statistical analysis and HW-vs-simulation VCD alignment/comparison scripts, not raw experiment artifacts.

## Fixed server workspace
- Under `$WORKSPACE_ROOT`, keep the Git clone in `code/ramulator-examples/`. Update it with `git pull --ff-only` and keep its provenance `dirty: false`.
- `$WORK_ROOT` is `$WORKSPACE_ROOT/work`, with `vivado/`, `verilator/`, and `vcs/` scratch subdirectories. Never mirror scratch to the Mac. Managed runners may place generated execution artifacts here instead of repository-local ignored build directories.
- `$THESIS_STORE` is `$WORKSPACE_ROOT/thesis-store`, with `builds/`, `hw_runs/`, `sim_runs/`, and `vendor_sims/`. Mirror this store to the Mac using `scripts/pull_store.sh`.
- Remote runners register with `catalog.py register --no-ledger` (or rebuild with `sync --no-ledger`) so the server Git tree stays clean. Update and commit Git-tracked `ledger/*.tsv` from the Mac after pulling the store.
- All code in `scripts/` must support Python 3.8+ on Linux and Bash 3.2+ on macOS. Avoid newer typing syntax and Bash 4-only features.

## Toolchain and provenance
- `fpga/toolchain.json` is the single source of truth for active Ferrandi Bambu/Ramulator revisions and verified installations. Historical reference evidence does not authorize legacy toolchains for new runs.
- Use Vivado and Vitis 2022.2 for all new Alveo hardware builds and calibration. Verify tool banners and reused XO provenance before running vendor tools (`fpga/TOOLCHAIN.md`).
- Use the pinned Ferrandi Ramulator 2.1 revision for all new simulation runs. Verify the installed library before launching a replay or co-simulation.
- Never identify a toolchain run from the generic `2026.11` banner alone: record exact repo commit, Bambu commit/binary path and SHA256, Ramulator shared-library SHA256, Verilator version, and YAML config in a `manifest.json`.
- Keep generated FPGA and simulation artifacts under ignored build directories (`.runs/`, `.fpga/`). Never alter inputs, logs, or temporary files of an active build.
- Server modifications are performed by the user unless the user explicitly changes the read-only restriction for the assistant. Provide commands or patches instead.

## Reproducibility and anti-hallucination rules
- Do not create one-off scripts in the repo root or external scratch/outputs directories. Reproducible workflows must live in `scripts/` or the existing package modules.
- Never report cycle counts, latencies, or MAPE from memory or ad-hoc log scraping. Every reported metric must cite the exact command run, its `manifest.json`, and the generated `.tsv`/`.json` artifact.
- Before editing, state the exact files to be touched and why. Keep changes scoped to one concern; do not reformat or modify unrelated files.
- Run the relevant unit tests (and `memory_benchmark --self-test` when touching benchmark code) before finishing any code change.

## HACC execution workspace
- Load HACC account, domain, build node and workspace from `scripts/remotes.env`.
- Default `HACC_REMOTE_WORK="hacc-workspace"` is separate from legacy `hacc-ramcal`.
- Under `$HOME/$HACC_REMOTE_WORK/`, use `bin/hacc_node_runner.sh`, immutable
  `staged/<build_id>/` bundles shared over NFS between the configured build node
  and FPGA nodes, and `runs/booking-<booking_id>/<hw_run_id>/` outputs.
- Keep per-node execution locks on local `/tmp`, never on NFS. Collect outputs
  into `$THESIS_STORE/hw_runs/` before local catalog registration.
