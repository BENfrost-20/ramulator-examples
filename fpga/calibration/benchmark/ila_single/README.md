# Single-ILA memory benchmark

## Suite capture on Alveo

The suite variant is available for U55C HBM[0], U280 HBM[0], U280 DDR[0] and
U250 DDR[0]. One image per target runs all seven benchmark modes. The ILA
samples the accelerator bus at 100 MHz and triggers on the kernel start
pulse. It captures AXI handshakes and payload metadata at tap A and records
the five accepted AXI channels at tap C with native controller cycle numbers.
The controller sampler preserves simultaneous events in one record and
reports FIFO overflow. The period of each tap is recorded after routing.

On Ferrandi, set `prepared` to a verified packaged benchmark for the chosen
`target`. This image uses Vivado and Vitis 2022.2.

```bash
FPGA_BENCHMARK_TARGET="$target" FPGA_BENCHMARK_ILA_SINGLE=1 \
    FPGA_BENCHMARK_ILA_TIMESTAMPS=1 FPGA_BENCHMARK_ILA_SUITE=1 \
    FPGA_BENCHMARK_PREPARED="$prepared" \
    bash fpga/calibration/benchmark/build-hacc.sh "$HOME/single-ila-bundles"
```

In the deployed bundle, use `ila-single/run-suite-hacc.sh`. With `booking`
set to the valid booking number and `bundle` to the archive path on the
reserved node, the runner acquires all seven cases by default.

```bash
runner=$(mktemp) &&
tar -xOzf "$bundle" ila-single/run-suite-hacc.sh > "$runner" &&
bash "$runner" "$booking" "$(hostname -s)" "$bundle"
```

Pass one mode as a fourth argument to acquire it alone. The defaults are
short cases sized for the 2,048-sample capture buffer. Each mode exports its
original `ila/single.vcd` and `ila/single.csv`, host counters, and decoded
events when validation passes. Check `capture-status.tsv` and the per-mode
logs for missing drain, incomplete handshakes, or FIFO overflow. Preserve the
raw files and record the timebase when rendering an aligned view. The C
event list gives native cycles. Comparison across taps requires qualified
marker alignment and transaction pairing.

## Historical U55C repeat prototype

This prototype measures four isolated reads in the existing `repeat` workload.
A kernel-clock ILA samples the accepted A address and first A response. Two
separate registered toggles notify it of accepted AR and R at HBM AXI_00.
The routed binding check verifies A against the accelerator master and C
against the HBM ingress. C backpressure, multibeat responses, inconsistent
read ordering, and fewer than 16 C cycles between successive events on the
same channel set a sticky invalid flag. The decoder also checks the event
counts, pairing, A response readiness, trigger location, and the host oracle.
Debug logic observes AXI without driving any datapath signal. The
[AMD single-bit CDC macro](https://docs.amd.com/r/2022.2-English/ug1353-versal-architecture-ai-libraries/XPM_CDC_SINGLE)
requires two or more destination samples per toggle level.

## Ferrandi build

Use a fresh checkout of this branch, the checked U55C 2022.2 platform, and the
existing packaged `memory_benchmark` XO for U55C at 100 MHz. Set
`FPGA_BUILD_ENV` to the verified Ferrandi environment and `prepared` to the
directory containing that XO, its receipts, and its trace-capable host.
The launcher checks the XO release metadata and archived source hashes.

```bash
FPGA_BENCHMARK_TARGET=u55c FPGA_BENCHMARK_ILA_SINGLE=1 \
    FPGA_BENCHMARK_PREPARED="$prepared" \
    bash fpga/calibration/benchmark/build-hacc.sh "$HOME/single-ila-bundles"
```

The two synthesis hooks preserve the one ILA inside the kernel and the CDC
inside HMSS. The implementation hook connects the three notification/status
probes inside the dynamic region and the routed gate checks the binding,
100/450 MHz clocks, setup and hold. Inspect `hw/ila-single/preflight.log`,
`hw/link.log`, the exported `ila-single/routed-cdc.rpt`, and the routed timing
reports before using the bundle. This is the first build of the combined
netlist and its single-ILA LTX. Any failed binding or missing exported probe
blocks bundle creation.

## Phase sweep and debug delay

Use the Vivado 2022.2 simulator and matching XPM model. Run this in a fresh
working directory with the 2022.2 settings loaded and `scripts` set to the
absolute path of this directory in the branch.

```bash
xvlog -sv "$XILINX_VIVADO/data/ip/xpm/xpm_cdc/hdl/xpm_cdc.sv" \
    "$scripts/events.v" "$scripts/events_tb.sv"
xvlog "$XILINX_VIVADO/data/verilog/src/glbl.v"
xelab work.events_tb work.glbl -s single_events_sweep
xsim single_events_sweep -runall
```

The test sweeps 40 phase offsets and checks AR and R independently at the
ILA input edge. In the ideal cycle model, registration adds one 450 MHz
cycle before the toggle changes. The first synchronizer edge adds up to
one 100 MHz cycle of phase wait. The second stage and the ILA input edge
add two 100 MHz cycles. The common ILA input pipeline cancels in the
difference. The ideal delay envelope for each channel is about
2.222–3.222 accelerator cycles. Those values describe the model.

For each channel, use a measured independently timed marker through the same
implemented path or derive a routed bound. For the latter, trace the event
register and toggle, verify the two XPM synchronizer stages and local ILA
sampling, and include source clock-to-Q, route delay to the first destination
stage, capture aperture, clock skew and uncertainty. Use the actual clock
relationship and account for phase across its relevant range. Record whether
the estimate assumes timely synchronizer resolution and save the timing/CDC
evidence. Record separate `d_AR` and `d_R` intervals in 100 MHz cycles and an
`evidence` string pointing to the routed bound or the marker data. A fixed
clock-phase relationship can preserve a bias over all four reads.

## Capture on a reserved U55C

Extract the bundle, verify `sha256sum -c SHA256SUMS`, source XRT, and build
the host with `python3 build.py`. Use the BDF and XVC endpoint of the
reserved board. Start the passing host case in its own terminal.

```bash
env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" \
    trace repeat 65536 4 0 12345 repeat.csv | tee repeat.log
```

At `RAMCAL_TRACE_READY`, open the capture from the Vivado 2022.2 terminal.

```bash
vivado -mode batch -nolog -nojournal -source ila-single/capture.tcl \
    -tclargs "$hw_server_url" "$hw_device_name" fpga_kernel.ltx repeat-single
```

Type `go` when `RAMCAL_SINGLE_ILA_ARMED` appears. The host reuses its previous
pause text, which refers to two ILAs. Retain the host PASS and same-launch
CSV, the raw ILA CSV, bundle manifest, LTX and timing evidence.

```bash
python3 ila-single/decode.py repeat-single/single.csv repeat.csv
python3 ila-single/decode.py repeat-single/single.csv repeat.csv --calibration debug-delay.json
```

The first invocation reports only raw means. With qualified delay bounds
the second reports interval estimates for `C_AR_seen - A_AR - d_AR` and
`A_R - C_R_seen + d_R`. It compares their sum to the archived repeat
median of 12 accelerator cycles in
[booking 99877](../../results/ila-ac-20261130/analysis/ila-ramcal-99877-report.md).
The archived observation checks consistency of the round trip. Directional
qualification comes from the independent debug-delay evidence.

## Waveform export

From the repository root, export the original Hardware Manager CSV:

```bash
python3 -m fpga.calibration.benchmark.ila_single.export_vcd \
    repeat-single/single.csv repeat-hardware.vcd
```

The VCD origin is buffer sample 0, with the first trigger at sample 16.
Each sample is 10 ns apart in the VCD, based on the constrained kernel
clock period. The file records the input SHA-256 and holds each signal
value until the next sample. The C markers are sampled CDC notifications
in the kernel clock domain. The native HBM AXI event timestamps, address
and ID are unavailable in this capture.

## Rearmable DDR suites

U250 and U280 DDR suite builds instantiate a controller-clock VIO named
`ramcal_sampler_control`. The output is an arm bit, initially zero.
The four-bit input contains ready in bit 3 and sticky errors in bits 2:0.
Bit 0 reports AXI traffic before FIFO readiness, bit 1 reports overflow,
and bit 2 reports controller reset after startup. Disarming clears the
FIFO, serializer and error state. Arm and FIFO status cross clock domains
through XPM synchronizers.

The host first initializes the BO. Hardware Manager disarms, checks cleared
status, arms and waits for ready before arming the ILA. After the benchmark
drains, the host waits for `collect` before reading the BO back. Hardware
Manager saves status, CSV and VCD and disarms. The runner then releases the
readback and performs the usual functional check. This prevents both host
transfers from filling the sampler FIFO during the capture epoch.

The host handshake is opt-in through `RAMCAL_TRACE_HOLD_READBACK`.
The finalized DDR suite runner enables it through the manifest capture_protocol and requires the control VIO. It selects
the public XVC endpoint using the card's BDF and supports Hardware Manager
2023.2 and 2024.2. FPGA images are built with 2022.2.

When linking an existing verified XO with its original host manifest,
finalize the exported hardware bundle with the current acquisition host:

```bash
python3 -B fpga/calibration/benchmark/ila_single/finalize-rearm-bundle.py \
  /absolute/path/hardware-bundle.tar.gz /absolute/path/ddr-rearm-suite.tar.gz
```

The finalizer requires the expected target-specific verified XO fingerprint and a rearm control
VIO in the LTX, verifies the original bundle checksums, and records the
acquisition source overrides separately. The xclbin remains byte-identical.
It generates new complete checksums and an archive checksum. The original
hardware manifest, acquisition sources and checksum list remain in
`provenance/`.

On a reserved `hacc-legacy-01`, set `booking` and `bundle`, then use the
suite runner shown above. Pass `repeat` as its fourth argument for the
initial control acquisition. Each successful capture records VIO status 8
in `ila/sampler-status.txt`. A status error retains the raw acquisition
and fails the case. The seven default modes remain repeat, chase, stride,
word-write, byte-write, mixed and read4.
