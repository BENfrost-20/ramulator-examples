# Directional AXI profiles

The bridge format stores the controller period and the read forward, read
return, write forward and write return deadlines in ninths of a picosecond.
The remaining fields contain read pipeline cycles, posted response cycles, the
accelerator and controller AW/W gaps, and controller data width. Scheduled
deadlines precede sampling on the relevant clocks.

U280 DDR uses the latest qualified booking 101050. It uses a 300 MHz controller
and reuses the already validated U250 DDR deadlines from booking 101023 because
the resulting 27/36 read and 40/25 W/B transport cycles fall within the U280
ordinary ILA intervals. AW takes 39 cycles in the simulation. The observed
stall in the third read of read4 stays in MAPE and does not change the fixed
transport or DRAM configuration. U250 DDR retains its booking 101023 profile.

U55C HBM and U280 HBM use the qualified direction estimates from booking
100939. The nominal changes place reads and writes near the measured ranges
after clock quantization. Case-specific direction estimates can still differ
by an edge. End-to-end counters and latencies retain their archived values.
The previously measured controller AW/W gaps remain board-specific.

For U280 DDR end-to-end comparisons with the stock testbench, use
[u280-ddr-native.xml](u280-ddr-native.xml) with
`--ramulator-calibration` and the archived U280 DDR YAML with
`--ramulator-profile`. The XML supplies nanoseconds. The AXI RTL
converts them to 108/204 read ticks and 160/100 write ticks. The return
values include the controller cycles bundled into this direct model.
For the archived test harness, the equivalent option is
`--native-delay-ticks 108 204 160 100`.
