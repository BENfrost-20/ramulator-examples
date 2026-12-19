# Operational runbook

Run commands from the repository root. Replace uppercase IDs, angle-bracket
placeholders and `/path/to/...` values locally. Server commands below are for the
user to execute: the assistant remains read-only there unless explicitly authorized.

## 1. Architecture & Storage Rules (Quick Mental Model)

| Layer | Location | Policy |
| --- | --- | --- |
| Git clone | `$WORKSPACE_ROOT/code/ramulator-examples` | Code, tests, configuration and minimal golden references; server provenance stays `dirty: false` |
| Ephemeral scratch | `$WORK_ROOT/{vivado,verilator,vcs}` | Disposable builds; never mirror to Mac |
| Unified archive | `$THESIS_STORE/{sim_runs,builds,hw_runs,vendor_sims,reports}` | Promoted evidence, manifests, waveforms, bundles and reports |
| External index | `$THESIS_STORE/catalog.sqlite` | Rebuilt from entry manifests |
| Summary tables | [ledger/](ledger/) (`*.tsv`) | Git-tracked catalog exports, reviewed on Mac |

**Golden rule:** server registration uses `--no-ledger`. Managed runners 02–05
do this unless `--update-ledger` is requested. Direct catalog register/sync does
not default to this protection: pass `--no-ledger` on servers. HACC defaults to
ledger export on its controlling machine; pass `--no-ledger` on a server.
Pull completed evidence to Mac with [pull_store.sh](scripts/pull_store.sh), then
sync and review ledgers there before an intentional commit. Never commit raw runs,
VCDs or ad-hoc reports, and never modify an active build's inputs, logs or scratch.

Pulls rebuild local SQLite and ledgers idempotently. Default catalog `sync`
preserves existing server-generated `artifacts.tsv` hashes and file `mtime`;
missing inventories are generated. Only explicit `sync --refresh-artifacts`
rehashes and rewrites existing inventories. `register` refreshes its entry's
inventory, so it is not a substitute for mirror-preserving `sync`.

## 2. One-Time Setup (Mac, Ferrandi, HACC)

Copy [env.example.sh](env.example.sh) to ignored `env.sh`, then edit locally:

```bash
cp env.example.sh env.sh
```

On Ferrandi set `WORKSPACE_ROOT=/path/to/workspace`, `WORK_ROOT` to
`$WORKSPACE_ROOT/work`, and `THESIS_STORE` to `$WORKSPACE_ROOT/thesis-store`.
On Mac choose an external local store; the fallback is `$HOME/thesis-store`.
Do not source unedited vendor paths on Mac. Offline tests need no vendor tools.

Configure `BAMBU_HLS`, `RAMULATOR2_DIR`, and pinned Verilator on `PATH`.
Source Vivado and Vitis **2022.2**, then Bambu settings. Set `FPGA_VIVADO` and
`FPGA_VPP` to verified executables if PATH discovery is insufficient. Configure
`FPGA_PLATFORM_XCU55C`, `FPGA_PLATFORM_XCU280`, and `FPGA_PLATFORM_XCU250` as
needed with development `.xpfm` paths. U280 DDR needs a verified `FPGA_PROFILE`
containing DDR resources; do not assume the default profile supports it.

Use [toolchain.json](fpga/toolchain.json) and [TOOLCHAIN.md](fpga/TOOLCHAIN.md)
as the authority, with [bambu-receipt.json](fpga/bambu-receipt.json) and
[platform receipts](fpga/profiles/). Verify reused XO provenance. Retain the
exact repository/Bambu revisions, binary/library hashes, Verilator version and
YAML evidence with each run's `manifest.json` and associated snapshots; a generic
release banner alone is insufficient. New simulations use pinned Ramulator 2.1.

Optional VCS setup uses `VCS_VIVADO`, `FPGA_VCS` (binary directory),
`VCS_SIMLIB_DIR`, `VCS_HOME` and license configuration. Independent historical
vendor-reference installations do not authorize legacy tools for new Alveo builds.
Wrapper 05 does not source `env.sh`; source it explicitly before using it.

Set these locally after adapting the example (do not execute placeholder paths):

```bash
export THESIS_STORE=/path/to/thesis-store
export WORK_ROOT=/path/to/work
export FPGA_VIVADO=/path/to/Xilinx/Vivado/2022.2/bin/vivado
export FPGA_VPP=/path/to/Xilinx/Vitis/2022.2/bin/v++
export FPGA_TOOLCHAIN_RECEIPT="$PWD/fpga/bambu-receipt.json"
# Optional override; otherwise selected automatically by board and memory:
# export FPGA_PLATFORM_RECEIPT=/path/to/verified-platform-receipt.json
export VCS_VIVADO=/path/to/verified/vendor-reference/bin/vivado
export FPGA_VCS=/path/to/vcs/bin
export VCS_SIMLIB_DIR=/path/to/reusable/vcs-simlib
export FERRANDI_HOST='<user>@<ferrandi-host>'
export FERRANDI_STORE=/path/to/remote/thesis-store
export FERRANDI_WORK_ROOT=/path/to/remote/work
```

Use the copied environment on both Mac and Ferrandi, but omit unavailable vendor
`source` lines on Mac. `BAMBU_HLS` is the installation prefix and
`RAMULATOR2_DIR` the pinned library prefix, as in the example. For remote status,
export the three `FERRANDI_*` variables above in the controlling shell or local
environment. Status uses `FERRANDI_HOST`, whereas pulling uses `FERRANDI_SSH`.

Configure trusted local [remotes.env](scripts/remotes.env): `FERRANDI_SSH`,
`FERRANDI_STORE`, `HACC_USER`, `HACC_DOMAIN`, `HACC_BUILD_NODE`,
`HACC_REMOTE_WORK` (default `hacc-workspace`, separate from legacy workspaces).
Keep actual infrastructure details out of shared documentation.

In that trusted local configuration set `FERRANDI_SSH='<user>@<ferrandi-host>'`,
`FERRANDI_STORE=/path/to/remote/thesis-store`, `HACC_USER='<user>'`,
`HACC_DOMAIN='<hacc-domain>'`, and `HACC_BUILD_NODE='<hacc-build-host>'`.
Replace placeholders before execution; the runners reject placeholder accounts.

Example SSH config:

```sshconfig
Host <hacc-build-host> <hacc-node>
    User <user>
    ControlMaster auto
    ControlPersist 10m
    ControlPath /tmp/ssh-%C
```

HACC orchestration itself sets ControlMaster, a short per-process `/tmp` socket,
ControlPersist 10m and ConnectTimeout 12 seconds. Under its HOME-relative workspace
it uses `bin/hacc_node_runner.sh`, immutable `staged/<build_id>/` shared over NFS,
and `runs/booking-<booking_id>/<hw_run_id>/`. Execution locks stay on node-local
`/tmp`, never NFS. Results are collected into `$THESIS_STORE/hw_runs` before registration.

## 3. Daily Workflows by Machine

### On Ferrandi (build & simulation host)

The user updates the fixed clone with `git pull --ff-only` and keeps it clean.
Configure scratch outside the clone without whitespace.

```bash
source env.sh
./scripts/00_check_env.sh --require-sim --strict-pin
# One case: this wrapper uses --tests, not --case.
./scripts/02_run_hls.sh --board xcu55c --memory hbm --tests smoke_axi_1ch
./scripts/02_run_hls.sh --board xcu55c --memory hbm --profile custom --suites micro
./scripts/02_run_hls.sh --board xcu55c --memory hbm --profile full
./scripts/02_run_hls.sh --board xcu55c --memory hbm --dry-run
```

HLS defaults to smoke, `J` or eight jobs, no golden comparison and no archived VCD.
Quick selects smoke/micro; full selects smoke, micro, openmp, gapbs, polybench,
machsuite. Missing PolyBench/MachSuite sources are skipped unless
`--strict-submodules` is set. HLS dry-run still creates scratch and checks the
environment but does not promote an entry. Both simulation wrappers require
explicit `--config` for U280 DDR and reject U55C DDR/U250 HBM.

```bash
# Default single/banked calibration probes; VCD enabled.
./scripts/03_run_calibration.sh --board xcu55c --memory hbm
./scripts/03_run_calibration.sh --board xcu55c --memory hbm \
  --case-file /path/to/cases.json --cases custom_probe --hw-ref HW_RUN_ID
./scripts/03_run_calibration.sh --board xcu55c --memory hbm --no-vcd
```

Custom files contain a JSON list of objects with `name`, `source`, `entry`,
`args` (C parameter names to XML value strings), and optional `flags` list.
Source paths resolve relative to the file. Custom cases augment defaults;
`--cases` selects names from the combined set. `--all-cases` currently does not
expand the default selection. `--compress-vcd` uses zstd when available.
MDPI counters are not automatically aligned with hardware ILA counters.
Calibration reports MDPI aggregate cycles; drain is unmeasured. Bambu elapsed
time combines build and execution, so `build_time_s` and `exec_time_s` remain
null rather than being inferred. VCD presence does not establish ILA alignment.

```bash
./scripts/04_build_fpga.sh --board xcu55c --memory hbm \
  --case memory_benchmark --detach --session u55c-base
./scripts/04_build_fpga.sh --board xcu55c --memory hbm \
  --case memory_benchmark --ila --detach --session u55c-ila
./scripts/04_build_fpga.sh --board xcu280 --memory hbm \
  --case memory_benchmark --detach --session u280-hbm
FPGA_PROFILE=/path/to/u280-ddr-profile.json ./scripts/04_build_fpga.sh \
  --board xcu280 --memory ddr --case memory_benchmark --detach --session u280-ddr
./scripts/04_build_fpga.sh --board xcu250 --memory ddr \
  --case memory_benchmark --detach --session u250-ddr
# Non-interactive monitoring; never attach to the job:
./scripts/status.sh
./scripts/status.sh --session u55c-base
./scripts/status.sh --session u55c-base --follow
# Intentional abort only:
./scripts/status.sh --kill u55c-base
```

ILA requires `memory_benchmark` at 10 ns. Append `--fix-adapter-log2` only for an
intentional compatibility-fix experiment. Builds retain bundles and selected
reports, not whole vendor scratch. Outside tmux, wrapper 04 starts a session by
default unless `--no-tmux` is supplied. Session launch is not build completion.

```bash
source env.sh
./scripts/05_run_vcs.sh --board xcu55c --memory hbm --case memory_benchmark \
  --mode export-dir --export-dir /path/to/vivado-export \
  --simlib /path/to/reusable/vcs-simlib --hw-ref HW_RUN_ID
# Compile a new reusable simlib and launch detached:
./scripts/05_run_vcs.sh --board xcu55c --memory hbm --case memory_benchmark \
  --mode export-dir --export-dir /path/to/vivado-export \
  --simlib /path/to/new/vcs-simlib --compile-simlib --detach --session vcs-reference
```

Reuse a library with `synopsys_sim.setup` and matching `vivado-release.txt`;
`--compile-simlib` builds a cache instead. Exports contain
`compile.sh`/`elaborate.sh`/`simulate.sh` or one opaque shell launcher, optionally
inside `vcs/`. Passing result rows are required, not just launcher success.
VCD collection is opt-in. The default U55C/HBM `hbm-reference` mode lacks the
reviewed historical `export_example_vcs.tcl` in this checkout: use explicit
`--mode export-dir`.
`--prepared` is parsed but rejected, not a workaround.

### On Mac (control, sync, HACC orchestration & analysis)

```bash
./scripts/01_local_tests.sh
# Set/export FERRANDI_HOST, FERRANDI_STORE and FERRANDI_WORK_ROOT first.
./scripts/status.sh --remote
./scripts/status.sh --remote --session u55c-base
./scripts/status.sh --remote --follow
# Intentional abort only:
./scripts/status.sh --remote --kill u55c-base
./scripts/pull_store.sh --dry-run
./scripts/pull_store.sh
# Repeat against an unchanged source: expect zero payload files retransferred.
./scripts/pull_store.sh
./scripts/pull_store.sh --full --entry builds/BUILD_ID
./scripts/pull_store.sh --full --entry sim_runs/SIM_RUN_ID
# Pull already syncs by default; rebuild explicitly after other local changes:
python3 scripts/catalog.py --store "$THESIS_STORE" sync
python3 scripts/catalog.py --store "$THESIS_STORE" list --kind builds
python3 scripts/catalog.py --store "$THESIS_STORE" list --kind hw_runs
python3 scripts/catalog.py --store "$THESIS_STORE" query \
  --sql 'SELECT sim_run_id, local_state, cases_passed, cases_total FROM sim_runs'
python3 scripts/catalog.py verify "$THESIS_STORE/builds/BUILD_ID"
```

There is **no `status` subcommand**: use list/query and verify. Metadata pulls
cover all four categories but exclude heavy payloads. They do not transfer scratch,
reports or remote SQLite. Entry/kind/all selections require full mode. Single-entry
full pulls automatically verify. Review regenerated ledgers on Mac.
Check rsync's per-file transfer output on the consecutive pull; protocol bytes
and file-list traffic are not retransferred payloads. Do not expect zero changes
while the server is still writing entries. Default sync does not rewrite the
mirrored inventories, avoiding inventory-only retransfers on the next pull.

```bash
./scripts/hacc_run.sh stage --build BUILD_ID --stage-node '<hacc-build-host>'
./scripts/hacc_run.sh inventory --node '<hacc-node>'
./scripts/hacc_run.sh run --node '<hacc-node>' --booking BOOKING_ID --build BUILD_ID
./scripts/hacc_run.sh trace --node '<hacc-node>' --booking BOOKING_ID --build BUILD_ID
./scripts/hacc_run.sh ila --node '<hacc-node>' --booking BOOKING_ID --build ILA_BUILD_ID
```

Use a booked node and compatible full build, instrumented for ILA when needed.
Build accepts a local store ID, directory or bundle. Execution normally checks/stages
the payload too; use `--skip-stage` only for an already shared exact build.
Even inventory installs the remote runner. These write actions are for the user
under the server restriction. Dry-run still inspects local builds/configuration.

```bash
python3 -m analysis.accuracy --store "$THESIS_STORE" --hw-run HW_RUN_ID
python3 -m analysis.speedup --store "$THESIS_STORE" --plot
python3 -m analysis.compare_traces --store "$THESIS_STORE" \
  --ref-run REFERENCE_ID --cand-run CANDIDATE_ID
python3 -m analysis.compare_traces --ref-file /path/to/reference.jsonl \
  --cand-file /path/to/candidate.csv
```

Offline analysis does not write the catalog. Pairing uses only `hw_ref_id` links
and `build_id`, never arbitrary latest runs. Missing measurements remain null;
counter alignment is not inferred. Trace comparison uses exact identities, not raw
VCD parsing. See [analysis/README.md](analysis/README.md) for schemas.
Every metric must cite the exact command, source `manifest.json`, and generated
TSV/JSON artifact; never report metrics from memory or ad-hoc log scraping.

## 4. Complete CLI Reference

Tables reflect wrapper source and Python implementations. Boolean switches default
off unless stated. Argparse entrypoints support `--help`; 01 only recognizes its
first argument. For 02–05, `--store PATH` defaults to `THESIS_STORE` or
`$HOME/thesis-store`; `--work-root PATH` defaults to `WORK_ROOT`, then `TMPDIR`,
then `/tmp` (04/05 use Python temporary-directory fallback). Configure WORK_ROOT
explicitly. Store/scratch must be outside the repository. Registration defaults
to no ledger export.

### [00_check_env.sh](scripts/00_check_env.sh)

| Required | Options/defaults | Scratch / archive |
| --- | --- | --- |
| None | `--out PATH` (stdout otherwise); `--require-sim`; `--strict-pin`; `--pin-file PATH` (repository toolchain JSON) | None; explicit output only, no registration |

### [01_local_tests.sh](scripts/01_local_tests.sh)

| Required | Options/defaults | Scratch / archive |
| --- | --- | --- |
| None | `--all-submodules` as first argument makes missing PolyBench/MachSuite fail rather than skip | Temporary C self-test directory, removed at exit; no archive |

### [02_run_hls.sh](scripts/02_run_hls.sh) / [run_hls.py](scripts/run_hls.py)

| Required | Options/defaults | Scratch / archive |
| --- | --- | --- |
| `--board {xcu250,xcu280,xcu55c}`, `--memory {hbm,ddr}` | `--profile {smoke,quick,full,custom}` (smoke); `--suites CSV` (custom only); repeatable `--tests PATTERN`; `--config PATH`; `--jobs N` (J or 8); `--tag`, `--notes` (empty); `--strict-submodules`; mutually exclusive `--compare` / `--no-compare` (comparison off); `--dry-run`; `--skip-pin-check`; `--update-ledger`; common locations above | work root / `verilator/<id>`; store `sim_runs/<id>` with manifest, receipts, summaries, logs/config snapshots; no VCD |

### [03_run_calibration.sh](scripts/03_run_calibration.sh) / [run_calibration.py](scripts/run_calibration.py)

| Required | Options/defaults | Scratch / archive |
| --- | --- | --- |
| `--board {xcu250,xcu280,xcu55c}`, `--memory {hbm,ddr}` | `--cases CSV`; `--case-file PATH`; `--all-cases` (conflicts with cases; currently no expansion); `--config PATH` (board YAML); `--hw-ref ID`; `--period-ns N` (case/board period if omitted); `--jobs N` (J or 8); `--tag`, `--notes` (empty); `--no-vcd`; `--compress-vcd` (requires VCD); `--dry-run`; `--skip-pin-check`; `--update-ledger`; common locations | work root / `verilator/<id>`; store `sim_runs/<id>`, metrics, receipts, YAML, logs and default VCD |

### [04_build_fpga.sh](scripts/04_build_fpga.sh) / [build_fpga.py](scripts/build_fpga.py)

| Required | Options/defaults | Scratch / archive |
| --- | --- | --- |
| `--board NAME`, `--memory {hbm,ddr}`, `--case NAME` (one exact supported case) | `--period-ns N` (10); `--jobs N` (FPGA_JOBS, J, then 8); `--memory-maps MAPS` (profile-derived); `--platform PATH` (board environment); `--tag`, `--notes`, `--session`; `--ila`; `--detach`; `--no-tmux` (conflicts with detach/session); `--fix-adapter-log2` (off); `--extra-args STRING` (only adapter-log2 switches); `--skip-pin-check`; `--update-ledger`; `--dry-run`; common locations | work root / `vivado/<id>`, shared IP cache/tmux logs under vivado; store `builds/<id>` bundle, host, XO, manifest and reports |

### [05_run_vcs.sh](scripts/05_run_vcs.sh) / [run_vcs.py](scripts/run_vcs.py)

| Required | Options/defaults | Scratch / archive |
| --- | --- | --- |
| `--board {xcu250,xcu280,xcu55c}`, `--memory {hbm,ddr}`, `--case NAME`; `--simlib PATH` or VCS_SIMLIB_DIR; `--export-dir PATH` in export-dir mode | `--mode {hbm-reference,export-dir}` (U55C HBM: hbm-reference; otherwise export-dir); `--prepared PATH` (rejected); `--vivado PATH` (VCS_VIVADO, FPGA_VIVADO, vivado); `--vcs-bin DIR` (FPGA_VCS, then vcs PATH directory); `--hw-ref ID`; `--compile-simlib`; `--vcd`; `--detach`; `--session` (run ID); `--tag`, `--notes`; `--timeout SECONDS` (3600, maximum 86400 per phase); `--jobs N` (J or 8); `--dry-run`; `--skip-pin-check`; `--update-ledger`; common locations | work root / `vcs/<id>`, detached logs under vcs/tmux; store `vendor_sims/<id>` results, traces, receipts, metrics, logs, optional VCD |

### [hacc_run.sh](scripts/hacc_run.sh) / [hacc_run.py](scripts/hacc_run.py)

| Actions / requirements | Options/defaults | Scratch / archive |
| --- | --- | --- |
| `inventory --node NODE`; `stage --build BUILD` (node from stage-node, node or HACC_BUILD_NODE); `run`, `trace`, `ila` require `--node NODE --booking ID --build BUILD` | `--stage-node NODE`; `--bdf BDF`; `--tag`, `--notes`, `--extra-args STRING`; `--remotes-env PATH` (scripts/remotes.env); `--no-reset` (reset normally enabled); `--skip-stage`; `--dry-run`; `--no-ledger` (export normally enabled); `--store PATH` (THESIS_STORE or HOME/thesis-store); `--ledger-dir PATH` (repo ledger) | Local temporary payload, remote HACC workspace; execution collects store `hw_runs/<id>`; stage/inventory do not register |

### [pull_store.sh](scripts/pull_store.sh)

| Required | Options/defaults | Scratch / archive |
| --- | --- | --- |
| Configured SSH/store or `--local-source DIR` | `--remotes-env PATH` (scripts/remotes.env); `--remote-ssh SPEC`; `--remote-store PATH`; `--local-store PATH` (THESIS_STORE or HOME/thesis-store); `--ledger-dir PATH` (repo ledger); `--local-source DIR`; `--meta-only` (default); `--full` with exactly one of `--entry KIND/ID`, `--kind KIND`, `--all`; `--dry-run`; `--no-sync`; `--verify`; `--help` / `-h` | No build scratch; local four store categories, rebuilt catalog and ledgers unless no-sync; source files never deleted |

### [catalog.py](scripts/catalog.py)

| Subcommand | Required / optional flags | Behavior |
| --- | --- | --- |
| `init` | Common locations below | Creates directories/schema and missing ledger tables |
| `sync` | `--no-ledger`; `--refresh-artifacts` (off) | Rebuilds catalog, preserves existing inventories by default, exports unless disabled |
| `register ENTRY_DIR` | `--kind KIND`; `--no-ledger` | Upserts entry, refreshes inventory, exports kind unless disabled |
| `verify ENTRY_DIR` | Common locations accepted | Verifies inventory; no registration |
| `list` | `--kind KIND` | Read-only TSV listing |
| `query` | `--sql SQL` | Read-only SELECT/WITH query, TSV output |

Common `--store PATH` (THESIS_STORE or HOME/thesis-store), `--ledger-dir PATH`
(repo ledger) work before/after catalog subcommands. Kinds: builds, hw_runs,
sim_runs, vendor_sims. No scratch; database is `$THESIS_STORE/catalog.sqlite`.

### [status.sh](scripts/status.sh)

| Required | Options/defaults | Scratch / archive |
| --- | --- | --- |
| None locally; remote requires SSH target and remote store/work paths | `--remote` (off); `--host` (FERRANDI_HOST); `--remote-store` (FERRANDI_STORE); `--remote-work-root` (FERRANDI_WORK_ROOT); `--lines N` (20, positive); `--session NAME`; `--follow` / `-f`; `--kill SESSION`; `--dry-run` | Read-only snapshots/log tails, except explicit kill; no output entry. Local paths: THESIS_STORE or HOME/thesis-store; WORK_ROOT, TMPDIR, then /tmp |

Remote overrides require `--remote`. Kill conflicts with session/follow.
Session filters apply to log selection, not the global session/process list;
the newest matching build/VCS log is tailed. Follow requires a matching log.

### Offline analysis

| Module | Required | Options/defaults | Output |
| --- | --- | --- | --- |
| [analysis.accuracy](analysis/accuracy.py) | None | Common options; `--hw-run ID`, `--sim-run ID`, `--vcs-run ID` (explicit-link pairing otherwise) | Accuracy tables, JSON, Markdown, LaTeX |
| [analysis.speedup](analysis/speedup.py) | None | Same pairing options; `--plot` (off; matplotlib optional) | Timing reports; optional PNG/PDF |
| [analysis.compare_traces](analysis/compare_traces.py) | Exactly one of `--ref-run ID` / `--ref-file PATH`, and one of `--cand-run ID` / `--cand-file PATH` | Common options | trace_diff.json, trace_diff.md |

Common options: `--store PATH` (THESIS_STORE or HOME/thesis-store), `--board`,
`--memory` (no filters), `--out PATH` (UTC timestamp directory under store reports),
`--allow-in-repo` (off). No build scratch or catalog writes; keep reports external.

## 5. Operational Troubleshooting & Recovery

### tmux sessions

Always monitor with `./scripts/status.sh` locally or `./scripts/status.sh --remote`
from Mac, never with `tmux attach`. Ctrl+C during `--follow` stops monitoring,
not the build; Ctrl+C inside an attached job can cause `KeyboardInterrupt` and
abort it. If already attached, press Ctrl+b, then d to detach without stopping.
Use `--kill SESSION` only for an intentional abort.

Inspect `$WORK_ROOT/vivado/tmux/<session>.log`, entry `build.log` and
`manifest.json`. Confirm vendor children stopped before cleanup; session exit
alone is insufficient evidence. Never alter active scratch.

### Failed-entry cleanup and catalog recovery

Preserve failure evidence. After confirming the run stopped and inspecting the
exact failed entry, move it outside indexed categories, then rebuild on Mac:

```bash
mkdir -p "$THESIS_STORE/quarantine/sim_runs"
mv "$THESIS_STORE/sim_runs/FAILED_ID" "$THESIS_STORE/quarantine/sim_runs/FAILED_ID"
python3 scripts/catalog.py --store "$THESIS_STORE" sync
```

Use the corresponding category for build/hardware/vendor failures. Sync removes
stale rows; register alone does not. On servers the user performs cleanup and
uses `sync --no-ledger`. A later pull can restore a local quarantined entry if it
still exists remotely. Preserve original manifests and inventories.

On the server, after confirming all associated processes have stopped, also move
the corresponding scratch directory out of its normal location (or remove it
after reviewing the retained evidence). For example, for a failed FPGA build:

```bash
mkdir -p "$THESIS_STORE/quarantine/builds" "$WORK_ROOT/quarantine/vivado"
mv "$THESIS_STORE/builds/FAILED_ID" "$THESIS_STORE/quarantine/builds/FAILED_ID"
mv "$WORK_ROOT/vivado/FAILED_ID" "$WORK_ROOT/quarantine/vivado/FAILED_ID"
python3 scripts/catalog.py --store "$THESIS_STORE" sync --no-ledger
```

Use `verilator` for simulation scratch and `vcs` for vendor scratch; hardware
execution scratch is in the HACC workspace, not a local Vivado build directory.

### MinimalAXI4Adapter synthesis and receipts

A known Vivado synthesis compatibility issue involves the generated
`MinimalAXI4Adapter` log2 function. Wrapper 04 exposes `--fix-adapter-log2` as
an **opt-in** generation/preparation/packaging policy. Do not silently enable it
or patch an active build. Use a new build identity and retain the manifest's
`fix_adapter_log2` value. Lower-level driver defaults are not wrapper policy.
Unsupported interfaces must fail, not be substituted.
Preserve the preparation's `original/` sources and `adapter.diff` with the
prepared evidence; never hand-edit them to conceal a synthesis workaround.

### Inventory refresh versus mirror-preserving sync

Use ordinary `sync` after pulling or quarantining entries. Use an explicit
refresh only on a complete, authoritative local entry set after intentional
artifact changes; on a metadata-only mirror it would replace authoritative
hash coverage with the files present locally.

```bash
# Explicit opt-in on an authoritative server store (user-executed):
python3 scripts/catalog.py --store "$THESIS_STORE" sync --refresh-artifacts --no-ledger
```

On Mac, omit `--no-ledger` only when intentionally regenerating the committed
summaries. Refresh rewrites existing inventories and their `mtime`; default
sync preserves them while rebuilding local availability state in SQLite.

For pin failures verify [bambu-receipt.json](fpga/bambu-receipt.json), the selected
[platform receipt](fpga/profiles/), exact binary/library hashes and
[toolchain policy](fpga/TOOLCHAIN.md). For resource errors check verified deployment
profiles and board/memory mappings, rather than guessing banks. Do not normalize
production mismatches with `--skip-pin-check`. For VCS check simlib release
receipts and use a reviewed export-dir payload; relabeling the mode does not
restore the missing HBM exporter.
