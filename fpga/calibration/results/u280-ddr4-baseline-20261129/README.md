# U280 DDR4 spaced-read baseline on HACC

On 29 November 2026, booking 99817 ran three 1,000-read acquisitions on
`hacc-legacy-01` at user BDF `0000:af:00.1`. The U280 used the
`xilinx_u280_gen3x16_xdma_base_1` shell, XRT 2.16.204 (2023.2), `DDR[0]`
and a 100 MHz kernel clock. The read buffer address was `0x1000000100` in
all three acquisitions. The host verified the AXI responses and data.
The CSV measures the time from the recorded AR tick to the recorded R
tick on the kernel side. Both return-related columns hold the same tick.

This run reused the matched `spaced-u280-ddr-2022.2-hacc.tar.gz` image
built on 24 November. Its source revision is
`365c5c6b3e99fa9c25fee0bf280ae6df480be38c`. See the
[matched campaign](../../../hbm_reference/PROBE.md#matched-20222-bitstream-builds).
The [run receipt](provenance/run.json) and the
[bundle hashes](provenance/bundle-SHA256SUMS) identify the original image,
tool versions, host sources and platform. Load XRT on the reserved node and
verify the archive checksums before running the original host:

```bash
python3 host-build.py
for rep in 1 2 3; do
  env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" "ddr-baseline-$rep.csv"
done
```

The [summary](summary.tsv) pools 3,000 reads per date on the same node.
P50, P99 and maximum remained at 28, 62 and 72 cycles. P95 moved from
32 to 34 cycles. This is a repeat of the spaced-read workload. A paired
seven-mode DDR4 campaign will require the corresponding suite image.

```bash
shasum -a 256 -c SHA256SUMS
python3 summarize.py > /tmp/u280-ddr4-baseline-20261129.tsv
cmp summary.tsv /tmp/u280-ddr4-baseline-20261129.tsv
```
