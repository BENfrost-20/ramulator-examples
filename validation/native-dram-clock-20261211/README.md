# Seven-mode replay with the native DRAM clock

This archive contains the runner sources, immutable case inputs, Ferrandi
toolchain receipts, functional waveforms, and timing comparisons from December
11, 2026.

## Toolchain and source decision

The simulation used Bambu `6103a06d60b10b47a9e398d450a804ba4ffb2b95`,
bundled Ramulator `8a4abd44eb03e0cb1b4a2aa2034888b92330de37`, Verilator
5.052, GCC 13.1.0, and Python 3.8.10. The [simulation install hashes](evidence/toolchain/simulation.sha256)
identify the Bambu binary and the Ramulator shared library used on Ferrandi.
The per-board `inputs/*/provenance.json` files retain the original calibration
provenance, including its historical library fingerprints.

The simulation-only rebuild completed successfully. The archived [first smoke log](evidence/toolchain/smoke.log.txt)
and exit code record the initial combined attempt. The separate
[transport smoke](evidence/toolchain/transport-preinstall.log.txt) measured
11 DRAM ticks for each 27.5 ns forward and return delay, and the
[HLS smoke retry](evidence/toolchain/hls-smoke-cxx20.log.txt) passed. Their
respective exit-code files and build logs are in
[toolchain evidence](evidence/toolchain/).

The stock Bambu testbench reproduces the calibrated end-to-end timings for
all four profiles. The archived timing adapter supports directional
comparisons at the controller tap. Both workflows use the same native
Ramulator clock.

## U55C functional suite with the stock Bambu testbench

The `--native-vcd` mode loads Bambu 6103a06d6's AXI memory model directly, uses its default AXI timing, and writes a VCD per case. The surrounding harness drives the archived U55C RTL and checks the original functional oracle, guard words, checksum and transaction counts. This run contains no ILA latency comparison. All seven cases passed on Ferrandi. The VCDs show a 1,111 ps interval between memory tick events.

```bash
toolchain="$HOME/thesis/toolchain-ramulator21-dca0351"
sha256sum -c evidence/toolchain/simulation.sha256 || exit 1
work=$(mktemp -d "$HOME/ramcal-functional.XXXXXXXX")
nice -n 10 python3 -B replay.py u55c-hbm "$toolchain/PandA-bambu" \
  "$toolchain/sim-memory-clock.gV1q9me0" "$work/u55c-hbm-run" --native-vcd
```

The original run is under `~/ramcal-native-clock.KC2NsKlz/u55c-functional-vcd.mpyBmA4h` on Ferrandi. The hardware Bambu binary had the same SHA-256 before and after the run. The seven VCDs are losslessly gzip-compressed. Use `gzip -dc wave.vcd.gz > wave.vcd` to open a trace in a viewer that requires a plain VCD. The [wave hashes](evidence/u55c-functional-vcd/waves.sha256) refer to the uncompressed files. [Counters and checksums](evidence/u55c-functional-vcd/u55c-hbm-run/cycles.tsv)

- [repeat](evidence/u55c-functional-vcd/u55c-hbm-run/repeat/wave.vcd.gz)
- [chase](evidence/u55c-functional-vcd/u55c-hbm-run/chase/wave.vcd.gz)
- [stride](evidence/u55c-functional-vcd/u55c-hbm-run/stride/wave.vcd.gz)
- [word-write](evidence/u55c-functional-vcd/u55c-hbm-run/word-write/wave.vcd.gz)
- [byte-write](evidence/u55c-functional-vcd/u55c-hbm-run/byte-write/wave.vcd.gz)
- [mixed](evidence/u55c-functional-vcd/u55c-hbm-run/mixed/wave.vcd.gz)
- [read4](evidence/u55c-functional-vcd/u55c-hbm-run/read4/wave.vcd.gz)

## Replay with the current stock-testbench calibration

`replay.py` loads [the current XML and harness profiles](profiles/current/README.md)
by default. It runs the unmodified Bambu AXI memory model with 1,111 ps DRAM
ticks for HBM2 or 833 ps for DDR4. The U280 DDR comparison uses the [booking
101050 reference tables](evidence/u280-ddr-101050/). U250 DDR uses booking
101023, and both HBM targets use booking 100939.

On Ferrandi, run from this directory with the simulation-only install:

```bash
toolchain="$HOME/thesis/toolchain-ramulator21-dca0351"
sha256sum -c evidence/toolchain/simulation.sha256 || exit 1
work=$(mktemp -d "$HOME/ramcal-native.XXXXXXXX")
for board in u55c-hbm u280-hbm u280-ddr u250-ddr; do
  nice -n 10 python3 -B replay.py "$board" "$toolchain/PandA-bambu" \
    "$toolchain/sim-memory-clock.gV1q9me0" "$work/$board-run" || exit 1
done
python3 -B compare.py "$work" u55c-hbm u280-hbm u280-ddr u250-ddr
```

### Verified stock-testbench results

| Target | Core MAPE | Drain MAPE | AXI A MAPE |
| --- | ---: | ---: | ---: |
| U55C HBM | 1.931% | 1.922% | 1.674% |
| U280 HBM | 1.445% | 1.434% | 1.112% |
| U280 DDR | 1.246% | 1.238% | 0.945% |
| U250 DDR | 0.000% | 0.000% | 0.000% |

The [current results](evidence/current/) include per-case counters, paired
transactions, and timing receipts. The HBM harness applies the measured
three kernel cycles between AW and W. The direct configuration reproduces
all counters and transaction latencies from the controller-traced comparison.
For U280 DDR, the booking 101050 read4 outlier remains in MAPE.

Bambu's [resolved XML](evidence/current/xml-smoke-resolved.xml) confirms the
U280 DDR configuration generates the measured test settings. A separate
automatic HLS smoke probe stopped before issuing AXI requests. The seven-case
suite results use the stock RTL testbench and the calibrated parameters.

## Archived comparison with the original controller profiles

The original controller adapter and bridge profiles are in the
[historical source snapshot](https://github.com/BENfrost-20/ramulator-examples/tree/9497f930e5419a4b4180f5ca306ec72dbe260663/validation/native-dram-clock-20261211).
This archive retains the outputs, including the later
[directional transaction table](evidence/controller-replay/directional-transactions.tsv).
Run `compare.py` with `--archived-reference` to select the original U280 DDR
acquisition when regenerating historical comparison tables.

All 28 cases passed on Ferrandi. The corrected replay reproduced all 28 archived core and drain counter pairs and all 128 archived AXI A transaction latencies. The nine U55C reads recovered from 250 to 240 ns, matching the ILA. Raw simulation logs and build commands are under `~/ramcal-native-clock.KC2NsKlz/phase-replay.cbIs6jgo` on Ferrandi.

| Target | Core MAPE, initial → corrected | AXI A MAPE, initial → corrected |
| --- | ---: | ---: |
| U55C HBM | 2.496% → 1.931% | 2.846% → 1.674% |
| U280 HBM | 1.556% → 1.445% | 2.029% → 1.112% |
| U280 DDR | 1.887% → 1.887% | 1.919% → 1.919% |
| U250 DDR | 0.000% → 0.000% | 0.000% → 0.000% |

The `production` columns in the corrected tables refer to the replay with the archived controller timing. [Corrected MAPE](evidence/controller-replay/mape.tsv) · [Per-case counters](evidence/controller-replay/cycles-compared.tsv) · [U55C transactions](evidence/controller-replay/u55c-hbm-run/transactions.tsv)

## Initial replay with delays expressed in memory ticks

The replay used the exact archived RTL, seeds, address bases, inputs and memory YAML for booking 100939 (U55C HBM, U280 HBM, U280 DDR) and booking 101023 (U250 DDR). The reference uses the published replay for booking 100939 and the updated profile for booking 101023.

The replay connected each archived kernel to Bambu's production AXI memory testbench from Bambu 6103a06d6 with the Ramulator 8a4abd44 library. Accelerator time remained 10 ns per cycle. The testbench reported tCK 1,111 ps for HBM2 and 833 ps for DDR4. All 28 host oracles, guard checks and counters passed. The comparison matched every AXI transaction by case, direction, ordinal, address and write strobe.

The harness retains the archived nominal forward and return transport and the accelerator AW/W gap. It adds the legacy read pipeline and posted-write delay to the respective return durations supplied to the production testbench. It does not impose the old controller-side AW/W gap or model a separate physical tap C. The comparison uses the board model and the complete production testbench change, including the updated Ramulator library. It does not isolate a causal effect of clock quantization alone. No timing parameters were fit to the results.

The per-case counter MAPE weights each of the seven launches equally. The AXI A MAPE weights each of the 32 transactions equally per board, using AR-to-R for reads and W-to-B for writes when AW and W are separated. Comparisons at C and one-way latency estimates are outside this run.

- [MAPE results](evidence/mape.tsv)
- [Per-case cycle comparison](evidence/cycles-compared.tsv)
- Raw per-target cycle, transaction and applied delay files are under `evidence/<target>-run/`.
- Full remote logs and simulation binaries are in `~/ramcal-native-clock.KC2NsKlz` on Ferrandi.

## U55C controls for the nine slower reads

Nine U55C reads change from 240 to 250 ns at tap A, three each in repeat, stride and mixed. This accounts for the complete 1.172 percentage point increase in the 32-transaction AXI A MAPE.

Keeping the historical bridge and replacing just the Ramulator library with 8a4abd44 reproduced all seven archived core/drain counters and all 32 archived AXI A intervals. The old bridge already advanced Ramulator at its native DRAM tCK while processing its transport queue at the separate controller-interface clock.

The production testbench was also run with read delay tick counts derived from exact 900 MHz instead of the 1,111 ps representation in the YAML. The forward-only, return-only and combined controls yielded byte-identical counter and transaction tables to the production run. That clock representation difference alone cannot explain the increase.

An instrumented replay recorded AR acceptance, request submission to Ramulator, completion, RVALID and R acceptance for all 20 U55C reads. All seven replays reproduced the uninstrumented AXI events and counters exactly. On the second repeat read, submission moves from 40.000 to 42.149 ns relative to AR. Service from submission to completion is 17.778 ns in the historical bridge and 17.776 ns in the native-clock replay. Completion to RVALID moves from 182.222 ns to 183.315 ns. The production replay rounds the forward duration to 37 memory ticks and then waits for the next memory edge. It rounds the collapsed return duration to 165 memory ticks. The historical bridge schedules submission on its controller-interface edges and applies 46 controller-interface cycles plus 80 ns after completion.

Across the nine changed reads, RVALID moves from 240.000 ns to between 243.126 and 243.240 ns. The 100 MHz accelerator accepts the response at 250 ns. The hardware ILA measured 240 ns for all nine. The first mixed read is a separate discrepancy already present in both replays, with 260 ns simulated and 560 ns measured.

Historical submission timestamps use `c_req`. Completion and RVALID are reconstructed from the historical bridge as `c_resp - 46` controller cycles and `c_resp * (20/9 ns) + 80 ns`, respectively. The historical bridge records the cycle in which it observes completion. Native timestamps are observed directly in the simulation. The instrumented build and seven full logs are under `~/ramcal-native-clock.KC2NsKlz/edge-trace.kxC8LtYj` on Ferrandi.

- [Stage comparison for all 20 reads](evidence/diagnostic/u55c-read-edges.tsv)
- [Native-clock edge trace](evidence/diagnostic/u55c-read-edges.log.txt)
- [Other U55C controls](evidence/diagnostic/)
