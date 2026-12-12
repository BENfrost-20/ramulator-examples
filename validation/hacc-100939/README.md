# Booking 100939 analysis and Ramulator 2.1 replay

All 28 host runs passed. Each Vivado VCD matches the corresponding CSV across all seven probes and 2,048 samples, including the trigger at sample 384. The VCD export time stamps are sample indices. Use the routed A period to convert them to physical time. The 128 captured tap A transactions match the simulation by mode, order, direction, address and write strobe. The benchmark reports one drain cycle after the core finishes in all 28 cases.

## Core cycle comparison

Each cell gives hardware / simulation cycles. The U250 replay uses U280 benchmark RTL as a substitute, with original U250 addresses and expected results.

| Test | U55C HBM | U280 HBM | U280 DDR | U250 DDR |
| --- | ---: | ---: | ---: | ---: |
| repeat | 113 / 113 | 113 / 113 | 135 / 135 | 155 / 135 |
| chase | 122 / 122 | 122 / 122 | 138 / 138 | 138 / 138 |
| stride | 113 / 113 | 125 / 113 | 135 / 135 | 135 / 135 |
| word-write | 86 / 86 | 86 / 86 | 102 / 102 | 102 / 102 |
| byte-write | 86 / 86 | 86 / 86 | 102 / 102 | 102 / 102 |
| mixed | 222 / 192 | 193 / 192 | 265 / 230 | 230 / 230 |
| read4 | 120 / 120 | 120 / 120 | 136 / 136 | 136 / 136 |

All four suites pass the software oracle, guards, status and read/write counts. There are 23 exact matches for core and drain cycles. Read4 issues four serial single beat accesses in these captures, so the results cover neither bursts nor outstanding request contention.

## HBM findings

Both targets expose a 100 MHz accelerator tap (A) and a nominal 450 MHz controller tap (C). The model uses a nominal 900 MHz internal HBM2 device clock (1,111 ps tCK). The four repeat reads are 260, 240, 240 and 240 ns at A on both boards, with 61, 54, 54 and 54 cycles at C. The round trip difference A minus C is 124.44 ns on the first read and 120 ns on the next three. Across both HBM captures, this difference ranges from 120 to 130 ns for reads. The bridge preserves the nominal 120 ns read transport. Its 40/80 ns forward/return split comes from the earlier replay and remains a model assumption.

Chase and read4 show four reads of 260 ns at A and 61 C cycles on both targets. All word and byte writes take 150 ns from W to B at A (180 ns from AW to B) and 13 C cycles from W to B. The difference between the W-to-B intervals is 121.11 ns. The existing bridge uses a nominal write transport of 116 ns plus edge quantization. It reproduces both intervals and preserves the three cycle AW-to-W gap at A. The measured gap at C is 22–23 cycles. B is an AXI response and cannot establish the time a write reaches the memory cells.

The first U55C mixed read takes 560 ns at A and 197 C cycles (437.78 ns). The model gives 260 ns and 61 C cycles. The first U280 stride read takes 380 ns at A and 116 C cycles (257.78 ns), against 260 ns and 61 C cycles in the model. In both, the excess is already visible at C and A minus C remains near its ordinary range. In U280 mixed, the second read is 250 ns at A versus 240 ns in simulation, with 54 C cycles in both. The missing A cycle can reflect transport or sampling phase. Mean absolute transaction interval errors at A/C are 9.38/9.44 ns for U55C and 4.06/3.82 ns for U280, including the isolated delays.

### Reference booking 100798

The [U55C-03 reference](../../fpga/calibration/results/ila-single-20261209/README.md) measured 139/140 core/drain cycles. Its read intervals at A were 260, 500, 240 and 240 ns. Booking 100939 gives 113/114 cycles and 260, 240, 240 and 240 ns. The 26-cycle reduction is entirely in read 2. Its C interval falls from 169 to 54 cycles, about 255.56 ns, while A minus C changes only from 124.44 to 120 ns. The close C and A deltas locate most of the excess at or beyond tap C. The available AXI signals cannot distinguish refresh, controller scheduling or another memory side delay. One acquisition per case cannot establish an anomaly rate.

## DDR findings

All 14 DDR captures have the sticky C invalid flag set on all 2,048 samples, beginning 384 samples before the benchmark trigger. Controller frames are present, including 16/20/28 frames in the read/write/mixed cases, but their timing is excluded. The RTL uses one flag for reset after startup, unavailable FIFO on a handshake, and overflow. The capture window cannot resolve which event set the flag. Tap A remains usable. Its reset is deasserted, handshakes and drain match the host, and addresses and strobes match the replay.

Ordinary A intervals are 30 cycles for reads and 22 cycles for writes, with AW and W accepted in the same A cycle. The U280 DDR mixed second write takes 57 cycles instead of 22, accounting for all 35 extra core cycles. The first U250 repeat read takes 50 cycles instead of 30, accounting for all 20 extra core cycles. The other DDR cases reproduce the A cycle counts. Mean absolute A interval errors are 10.94 ns for U280 and 6.27 ns for U250, driven by these two accesses. U250 A is routed at 9.999 ns; the testbench uses 10 ns.

DDR bridge settings come from the earlier U280 DDR calibration. They reproduce routine latency at A under the current test matrix. The present C captures cannot independently validate pipeline, transport or DDR command timing. Both YAMLs use resolved DDR4-2400 timing and geometry from the earlier XCI comparison and an empirical ClosedCAP(1) policy. The U250 sensitivity run with Open and the same bridge gave 132/136/132/102/102/227/134 core cycles in suite order. ClosedCAP(1) reproduces the steady A intervals better with the inherited bridge. The physical row policy remains unverified.

## Configurations and reproduction

Each target has a Ramulator YAML, a numeric AXI bridge file and a seven-case matrix generated from the host CSVs. The YAML models the device and command timings. The bridge sets transport, the effective read pipeline and the AXI write response. The table reports configured transport before edge rounding.

| Target | Device profile | C period | Read / write transport | Read pipeline / W-to-B | A / C AW-to-W |
| --- | --- | ---: | ---: | ---: | ---: |
| U55C HBM | HBM2 900 MHz, open | 2.222 ns | 120 / 116 ns | 46 / 13 C cycles | 3 / 23 cycles |
| U280 HBM | HBM2 900 MHz, open | 2.222 ns | 120 / 116 ns | 46 / 13 C cycles | 3 / 22 cycles |
| U280 DDR | DDR4-2400, ClosedCAP(1) | 3.332 ns | 203.5 / 213 ns | 17 / 1 C cycles | 0 / 1 cycles |
| U250 DDR | DDR4-2400, ClosedCAP(1) | 3.332 ns | 203.5 / 213 ns | 17 / 1 C cycles | 0 / 1 cycles |

The bridge file is ordered as C period, read forward, read return, write forward, write return, read pipeline, posted B, A write gap, C write gap and C data bytes. The first five fields use ninths of a picosecond. The bank offsets in [models.json](models.json) normalize captured XRT addresses to the selected bank. The model describes typical latency and leaves isolated hardware delays as residuals.

From the repo root, with the archived captures in `.fpga/hacc-results/booking-100939`:

```bash
toolchains="$HOME/Documents/HPC_25_26/thesis/toolchains"
python3 -B validation/hacc-100939/replay.py \
  --prefix "$toolchains/ramulator-2.1-macos-arm64" \
  --verilator "$toolchains/verilator-5.30.3-macos-arm64/bin/verilator" \
  --work .fpga/sim-100939

python3 -B validation/hacc-100939/analyze.py
python3 -B validation/hacc-100939/compare.py --work .fpga/sim-100939
```

The runner audits the pinned Ferrandi Ramulator 2.1 library against its receipt and checks the deployment RTL hashes. U55C and both U280 paths use exact deployment RTL. The U250 bundle contains the bitstream and manifest but no prepared RTL. Ferrandi SSH timed out during retrieval. Run with `--target u250-ddr --u250-rtl /path/to/prepared/rtl` to validate the native U250 RTL against the deployment manifest and replay the same cases. On Ferrandi the campaign candidate is `$HOME/ramcal-ila-suite.d4atkkkV/prepared-u250-ddr/rtl`.

The [hardware inventory](evidence/hardware.tsv), [cycle comparison](evidence/cycle-comparison.tsv), [transaction comparison](evidence/transaction-comparison.tsv) and provenance JSON record the paired evidence.

## U250 follow-up, booking 101023

The [repaired U250 acquisition](../hacc-101023/README.md) provides valid tap C
measurements for all seven cases and a replay using exact U250 deployment RTL.
Use its directional bridge calibration for the new U250 DDR captures.
The results above remain the booking 100939 comparison.
