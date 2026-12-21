# Single-ILA shared-timebase calibration suite

One image per target captures all seven modes: `repeat`, `chase`, `stride`,
`word-write`, `byte-write`, `mixed`, `read4`. Supported targets are
`xcu280/hbm`, `xcu55c/hbm`, `xcu280/ddr`, and `xcu250/ddr`.

## Unified build

Use Vivado and Vitis 2022.2 with the pinned Bambu toolchain. From the repository:

```bash
bash scripts/04_build_fpga.sh --board xcu280 --memory hbm \
  --case memory_benchmark --ila --no-tmux
```

The platform comes from `--platform` or `FPGA_PLATFORM_XCU280`. U280 DDR needs
`FPGA_PROFILE=fpga/profiles/boards-u280-ddr.json` (prefer an absolute path).
The matching platform receipt remains mandatory. Other targets use the same
command with their board and memory. Omitting `--ila` retains the base build.

The unified driver performs generation, preparation, XO packaging, single-ILA
preflight and fresh OOC IP synthesis, probe binding, routed CDC checks, marker
path extraction and setup/hold gates, followed by implementation report checks.
`hacc-bundle.tar.gz` contains the xclbin, LTX, portable trace host sources,
`ila-single/` scripts and metadata, marker reports, clock periods, manifest,
`SHA256SUMS` and `HACC_SHA256SUMS`. The store entry has a catalog artifact inventory.

## Automated capture

Configure account, domain, build node and workspace in `scripts/remotes.env`.
Run from the Mac with a valid booking for the reserved node:

```bash
BUILD_ID='replace-with-build-entry-id'
BOOKING='replace-with-valid-booking'
bash scripts/hacc_run.sh stage --build "$BUILD_ID"
bash scripts/hacc_run.sh ila --build "$BUILD_ID" \
  --node hacc-legacy-01 --booking "$BOOKING" --skip-stage --no-ledger
```

The default is the full suite. Add `--cases repeat,word-write,byte-write` for
a subset. Case names are suite modes, not simulation matrix case names.
`--matrix` is reserved for ordinary `run` and is rejected for ILA acquisition.
The host starts in trace mode and the runner waits for `RAMCAL_TRACE_READY`,
starts Hardware Manager, waits for `RAMCAL_SINGLE_ILA_ARMED`, then writes `go`
to the host FIFO. Each host must exit successfully and report `PASS`.

DDR uses the manifest's rearm protocol: after BO prefill, Hardware Manager
clears and arms the controller-clock VIO, then arms the ILA. After drain the
host waits for `collect` until Hardware Manager saves CSV/VCD and disarms.
Sticky sampler errors or invalid C events fail qualification; they are not
silently treated as latency measurements.

Options forwarded to the node are `--vivado-bin` (directory containing the
Hardware Manager executables), `--hw-device` (default `debug_bridge_0`),
`--xvc-device` and `--hw-server`. Their environment equivalents are
`HACC_VIVADO_BIN`, `HACC_HW_DEVICE`, `HACC_XVC_DEVICE`, `HACC_HW_SERVER`.
Without an external hw_server, XVC and hw_server start automatically on a
free local port pair. XVC discovery requires a unique accessible endpoint;
DDR derives the endpoint from the selected BDF. Hardware Manager auto-discovery
tries 2024.2, 2023.2 and 2022.2; this does not change the 2022.2 FPGA build.
The `healthy` status and missing-interface-UUID compatibility for XRT 2.16
and 2RP shells remains in the unified node selection/reset logic.

Staged bundles are immutable under `$HOME/$HACC_REMOTE_WORK/staged/`.
Execution takes a local `/tmp` node lock. Results return automatically to
`~/thesis-store/hw_runs/<HW_RUN_ID>/`, including per-case raw
`ila/single.csv`, `ila/single.vcd`, host CSV/logs, decoder output, capture
status, marker timing, node receipt and a cataloged run manifest. Staging uses
a separate `HACC_STAGE_SHA256SUMS` without rewriting bundle checksums.

## Decode and compare

```bash
HW_RUN_ID='replace-with-collected-run-id'
python3 -B scripts/extract_ila.py "$HOME/thesis-store/hw_runs/$HW_RUN_ID" \
  --profile scripts/profiles/hbm/calibration.xml \
  --output "$HOME/thesis-store/derived/$HW_RUN_ID"
python3 -B scripts/catalog.py verify "$HOME/thesis-store/hw_runs/$HW_RUN_ID"
```

`transactions.tsv` gives L_A and L_C from the later accepted request channel
through response, plus separate AW-to-B and W-to-B local write-ack intervals.
B denotes the accepted AXI BVALID/BREADY response, not DRAM-cell commit time.
`directions.tsv` gives per-transaction read/write forward/return bounds and a
direct comparison with the XML delays. Write forward is reported separately
for AW and W. The default profile follows the run memory; the HBM configuration
ID is `hbm-native-100939`. No profile or Ramulator YAML is modified.

The decoder checks the 2,048-sample window, trigger, host counts and drain,
CSV/VCD agreement, FIFO validity and serial single-beat pairing. Marker level
and ordering, 255-cycle launch spacing and bracketing qualify the alignment.
It intersects routed marker delay bounds plus one C period and reported
clock uncertainty. The taps have distinct timebases: A uses its routed period,
HBM C uses exact nominal 450 MHz after checking the rounded routed period,
and DDR C uses its routed period. The derived manifest retains both routed
and decoding periods. Bounds are conditional on that observation model; they do not include
an extra metastability cycle or unmodeled drift. Profile return delays can
include model pipeline effects, so residuals do not directly prescribe tuning.
`alignment.json` and the derived manifest preserve anchors, input hashes,
profile identity and command. Existing output directories are never overwritten.
