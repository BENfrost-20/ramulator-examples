# Current Bambu simulation profiles

These are the four active profiles for the seven-case calibration suite.
The XML supplies transport durations to the stock Bambu AXI testbench.
Each native Ramulator YAML supplies the corresponding DRAM configuration.
All four use the measured 100 MHz accelerator clock.

| Target | Bambu XML | Ramulator YAML | ILA booking | Read forward/return ticks | Write forward/return ticks | AW-to-W kernel cycles |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| U55C HBM | [XML](u55c-hbm.xml) | [HBM2](../../inputs/u55c-hbm/ramulator.yaml) | 100939 | 39/159 | 58/74 | 3 |
| U280 HBM | [XML](u280-hbm.xml) | [HBM2](../../inputs/u280-hbm/ramulator.yaml) | 100939 | 39/159 | 58/74 | 3 |
| U280 DDR | [XML](u280-ddr.xml) | [DDR4](../../inputs/u280-ddr/ramulator.yaml) | 101050 | 108/204 | 160/100 | 0 |
| U250 DDR | [XML](u250-ddr.xml) | [DDR4](../../inputs/u250-ddr/ramulator.yaml) | 101023 | 108/204 | 160/100 | 0 |

Use the listed YAML with `--ramulator-profile` and the matching XML with
`--ramulator-calibration`. The duration values in the XML use nanoseconds.
Bambu converts them to femtoseconds and the testbench rounds up to DRAM ticks.
The listed ticks match the verified testbench parameters. Return delays for
these end-to-end profiles include the modeled controller pipeline or posted
write-response delay.

The [write gap file](write-gaps.json) sets the accelerator-side AW-to-W gap
in the suite harness. A standalone Bambu XML invocation applies the four
transport delays. Reproducing the HBM core counters also requires the suite
harness to apply the measured three-cycle gap.

Board definitions and FPGA tool/platform receipts are documented in the
[hardware guide](../../../../fpga/TOOLCHAIN.md).
