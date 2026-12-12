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
FPGA_BENCHMARK_TARGET="$target" \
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

New DDR suite bundles record the capture protocol and require the routed
control VIO. The runner enables the readback handshake from that manifest.
Use the [archived finalizer](https://github.com/BENfrost-20/ramulator-examples/blob/af5862442fa018ff9acb5c652e1e129287b1f063/fpga/calibration/benchmark/ila_single/finalize-rearm-bundle.py)
when reproducing previously issued DDR bundles from their archived checkout.

On a reserved `hacc-legacy-01`, set `booking` and `bundle`, then use the
suite runner shown above. Pass `repeat` as its fourth argument for the
initial control acquisition. Each successful capture records VIO status 8
in `ila/sampler-status.txt`. A status error retains the raw acquisition
and fails the case. The seven default modes remain repeat, chase, stride,
word-write, byte-write, mixed and read4.

## Archived workflows

The previous A/C ILA, XRT trace and repeat-only single-ILA sources are
available in the [historical checkout](https://github.com/BENfrost-20/ramulator-examples/tree/af5862442fa018ff9acb5c652e1e129287b1f063).
