# U55C, U280 and U250 DDR4 benchmark capture at A and C

The instrumented images support the seven benchmark modes, smoke and
sweep. The trace command starts one chosen case after the host preloads the
buffer and the operator arms both ILAs. The regular image provides a reference
for comparing the effect of instrumentation on aggregate cycles.

## Build on Ferrandi

Select a board and memory target using the [shared build launcher](../README.md#build-the-base-or-ila-image-on-ferrandi).
Use the trace-capable host and the corresponding generation or package receipt.

```bash
FPGA_BENCHMARK_ILA_AC=1 bash fpga/calibration/benchmark/build-hacc.sh "$archive_dir"
```

Before calling `v++`, Vivado generates both ILA IPs and synthesizes a
small wrapper for each in a fresh project with the Vitis OOC settings.
Check `hw/ila/preflight.log` for the synthesis file lists and
`RAMCAL_ILA_PREFLIGHT_OK` for A (175 bits) and C (682 bits on U55C, 672 bits on U280 HBM or 882 bits on U280 DDR4 and U250). The two
Vitis synthesis hooks import the generated IPs and instantiate one ILA in
the kernel and the memory subsystem inside the dynamic region. The insertion
hook checks the generated wrapper width, the CDC frame layout and the IP
configuration before changing the wrapper. The implementation hook verifies
both instances and their clock connections before placement. A separate gate
checks routed setup and hold before bitstream generation. Export requires both
tap receipts, the matching LTX and the shared post-routing checks.

To run only the isolated IP check on Ferrandi, use a fresh directory in
`.fpga` and select the Vivado 2022.2 executable explicitly.

```bash
ila_scripts="$PWD/fpga/calibration/benchmark/ila"
mkdir -p .fpga
ila_check=$(mktemp -d "$PWD/.fpga/ila-preflight.XXXXXXXX")
vivado=/opt/Xilinx/Vivado/2022.2/bin/vivado
(
    set -e
    set -o pipefail
    "$vivado" -version
    cd "$ila_check"
    "$vivado" -mode batch -nojournal -nolog -source "$ila_scripts/preflight.tcl" \
        -tclargs xcu55c-fsvh2892-2L-e 175 682 135 2>&1 | tee preflight.log
)
```

| Tap | Sample clock | AXI payload |
| --- | ---: | --- |
| A at the kernel AXI port | 100 MHz | 64-bit addresses, 8-bit burst lengths, 4-bit strobes and observed IDs |
| C at U55C HBM AXI_00 | 450 MHz | 34-bit addresses, 4-bit burst lengths and 32-bit strobes |
| C at U280 HBM AXI_00 | 450 MHz | 33-bit addresses, 4-bit burst lengths and 32-bit strobes |
| C at U280 and U250 DDR4 MEM00 | DDR4 controller UI clock | 34-bit addresses, 8-bit burst lengths and 64-bit strobes |

Both probes record the five VALID/READY pairs, response codes and beat-ending
flags. The C binding checks constant request size and single-ID wiring on
each shell. C samples at its controller clock and sends groups of five
consecutive samples through a dual-clock FIFO to its ILA at 100 MHz.
The trigger is the first read address, write address or write data VALID
while the interface is out of reset. Each ILA stores 1,024 entries with
16 pre-trigger entries. The C decoder discards empty FIFO entries,
reconstructs contiguous controller cycles and rejects captures with FIFO
overflow. The sampler writes one frame every five native cycles regardless of
traffic. FIFO full drops debug frames and sets a sticky loss flag. The tap
observes AXI without driving READY or any datapath signal. Keep the tap binding
receipts next to the decoder.

The routed design must pass setup and hold before bitstream generation.
Use `xcu280-fsvh2892-2L-e 175 672 133` for U280 HBM,
`xcu280-fsvh2892-2L-e 175 882 175` for U280 DDR4 and
`xcu250-figd2104-2L-e 175 882 175` for U250. U250 passes the platform's
fixed 100 MHz `ACLK4` to the DDR4 capture logic.

This flow requires a fresh successful link and a reserved board with an XVC
path that can enumerate both cores. See [AMD Vivado DFX debug](https://docs.amd.com/r/2022.2-English/ug909-vivado-partial-reconfiguration/Using-Vivado-Debug-Cores?contentId=6RXT6dNGb92pz2ciU~bpGA) and
[Hardware Manager over XVC](https://docs.amd.com/r/2022.2-English/ug1393-vitis-application-acceleration/Debugging-Designs-Using-Vivado-Hardware-Manager?contentId=29nJ4tmPtgOL4RjVbNrX5w).

## Capture one case on HACC

Extract the instrumented bundle, verify `SHA256SUMS`, load XRT and compile
the host with `python3 build.py`. Set `bdf` to the reserved board's user function. In the first terminal run one short case. This example issues four
reads to fixed locations in a 256 KiB buffer. Use `4096` words for the 16 KiB
comparison. Use mode `stride` and four iterations for the one-region control.

```bash
env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" \
  trace read4 65536 1 0 12345 read4-256k.csv | tee read4-256k.log
```

At `RAMCAL_TRACE_READY`, the XRT host has programmed the image and loaded the
buffer. In a second terminal, use Vivado 2022.2 with the XVC-connected hardware
server for that reserved card. Set `hw_server_url` and `hw_device_name` to the
endpoint and device reported by that server. Run from the extracted bundle.

```bash
vivado -mode batch -nolog -nojournal -source ila/capture.tcl \
  -tclargs "$hw_server_url" "$hw_device_name" fpga_kernel.ltx read4-256k-ila
```

When this terminal prints `RAMCAL_ILAS_ARMED`, type `go` in the host terminal.
Keep the host CSV and log, both captured CSVs, LTX, bundle manifest and probe
receipts. Verify that the host reports PASS. The capture script attaches to
the loaded xclbin and exports separate CSVs for A and C.

```bash
python3 ila/probes.py decode a read4-256k-ila/a.csv read4-256k-ila/a.jsonl \
  --expect-reads 4 --expect-writes 0
python3 ila/probes.py decode c read4-256k-ila/c.csv read4-256k-ila/c.jsonl \
  --expect-reads 4 --expect-writes 0
```

The decoder reports accepted handshakes, maximum outstanding requests and
remaining requests at the window boundary. The expected-count options verify
a complete short window for the chosen read case. Check the write response and
request counts separately when width conversion or byte writes may change
the controller traffic. The C capture spans about 10 µs at the 100 MHz ILA clock. Use short launches first.

## Analyze the captures

The two CSVs use independent triggers and retain domain-local cycles. Use
[the per-tap AXI monitor](../../../../validation/axi_monitor.py) for occupancy,
stalls, strobes and local handshake latencies. This is also the analysis for
any `read4` capture with overlapping outstanding transactions.

Use [the transport analyzer](../../../../validation/transport.py) only on
isolated one-to-one, single-beat transactions. It computes `L_A - L_C`
in ns and equivalent cycles of both clocks. A local interval runs from the
AR handshake or the later of AW and W to the first response VALID. Clock
periods and the byte address offset still have to be correct. Trigger origins
and alignment uncertainty are needed for directional estimates. The analyzer
does not estimate clock drift.

For example, decode a four-read `repeat` launch with expected counts at each
tap, then use the decoded files and the measured periods and bus widths in
`timebase.json`. The `--same-launch` flag confirms both windows came from
that isolated host launch. A matching transaction count alone cannot establish
which repeated-address events belong together.

```bash
python3 -m validation.transport --a a.jsonl --c c.jsonl --timebase timebase.json \
  --local-only --same-launch --expect-reads 4 --expect-writes 0
```

The JSON requires `window_id` and a `period_ps` and `data_bytes` in each of
`a` and `c`. It accepts `c_to_a_offset_bytes` when verified. With qualified
`origin_ps` for both taps, an `alignment_id` and `uncertainty_ps`, omit
`--local-only` to also estimate A→C and C→A. Compare aggregate base and ILA
runs using the [sweep comparator](../../CAMPAIGN.md#hardware-results).
