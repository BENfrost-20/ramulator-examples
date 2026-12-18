# Repository working conventions


## Language and scope
- Write all new code comments, documentation, script messages, and Git commit messages in English.
- Conversation with the user may use Italian.
- This repository contains active code, tests, configurations, minimal golden references, and Git-tracked summary tables in `ledger/`. Historical campaigns and promoted results belong outside this repo (`$THESIS_STORE`, default `$HOME/thesis-store`). Do not commit raw run directories, VCDs, or ad-hoc reports here.
- `ledger/` contains reviewable summary tables generated from the external artifact catalog. `analysis/` contains statistical analysis and HW-vs-simulation VCD alignment/comparison scripts, not raw experiment artifacts.

## Toolchain and provenance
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
