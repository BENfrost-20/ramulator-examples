# U55C HBM2 benchmark suite on HACC

On 29 November 2026, booking 99820 ran the suite on `hacc-u55c-01`, user
BDF `0000:c4:00.1`. The image used one kernel compute unit at 100 MHz and
`m_axi_0` bound to `HBM[0]`. The 450 MHz clock in the image is the HBM AXI
clock. The node ran XRT 2.19.194 (2025.1) on Ubuntu 22.04.5. All seven
smoke cases and all 219 sweep launches passed the checksum, full buffer,
guard, AXI response and completion checks. The captured address was
`0x100` in HBM topology bank 0 for every launch.

## Reproduce the capture

The base revision is `fcdfb26b88764aaf527422e4c04c31ab42180a1a`.
Apply the following patches in order. The run manifest records the base
revision. The patch hashes in [run.json](provenance/run.json) identify the
additional source state used by the build.

1. [Suite and XRT host](provenance/patches/u55c-hacc-suite.patch)
2. [AXI transfer size timing fix](provenance/patches/u55c-axi-size-timing.patch)

The [generation receipt](provenance/generation.json) records the full Bambu
arguments, compiler selection `I386_CLANG13`, source hashes and original
RTL fingerprints. The HLS frontend was Ferrandi PandA 2026.11 at
`622610fd517e38cd1fb7a47f1dfc3314314a1778`, verified against its install
receipt. Vivado 2022.2 build 3671981 and Vitis 2022.2 build 3671529 built the hardware
image. The archived XRT host used `g++ -std=c++17 -O2`; the exact compiler
version was not captured. This hardware run used no Ramulator model.

From the original repository, with an absolute path to this evidence
directory in `evidence`, a fresh absolute worktree path in `rebuild`, and
an absolute output directory in `archive_dir`.

```bash
git worktree add --detach "$rebuild" fcdfb26b88764aaf527422e4c04c31ab42180a1a
git -C "$rebuild" apply "$evidence/provenance/patches/u55c-hacc-suite.patch"
git -C "$rebuild" apply "$evidence/provenance/patches/u55c-axi-size-timing.patch"
cd "$rebuild"
bash fpga/calibration/benchmark/build-hacc.sh "$archive_dir"
```

Set the Ferrandi Bambu executable and verified install receipt using the
site build environment. The patched launcher documents the default paths and
validates the development platform receipt. Compare the generated source and
prepared RTL hashes with [manifest.json](raw/manifest.json) before comparing
captures. Reconstruction from the base and the patches reproduced all five
prepared RTL hashes and the deployed host sources.

Deploy on a reserved U55C with shell `xilinx_u55c_gen3x16_xdma_base_3` and
application interface UUID `b7ac1abe-1e3e-1cb6-86d5-a81232452676`. Extract the
bundle, verify `SHA256SUMS`, load the node XRT environment and run:

```bash
python3 build.py
env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" smoke 1 smoke.csv
env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" sweep 3 sweep.csv
```

The original bundle and xclbin fingerprints are recorded in
[run.json](provenance/run.json) and [bundle-SHA256SUMS](provenance/bundle-SHA256SUMS).
The original full link passed with WNS +0.003 ns, WHS +0.009 ns and zero
routing errors. The archive, xclbin, XO and generated vendor work trees are
kept outside Git. The [timing excerpt](provenance/routed-timing-summary.txt)
and [route status](provenance/route-status.rpt) preserve the relevant checks.

## Results

```bash
shasum -a 256 -c SHA256SUMS
python3 summarize.py > /tmp/u55c-hbm2-suite-20261129.tsv
cmp summary.tsv /tmp/u55c-hbm2-suite-20261129.tsv
```

To recheck every FPGA checksum against a native run, build the guarded test
from the reconstructed worktree and pass the executable to the summarizer.

```bash
bench="$rebuild/fpga/calibration/benchmark"
cc -std=c11 -O2 -Wno-unknown-pragmas "$bench/memory_benchmark.c" \
  "$bench/test_memory_benchmark.c" -o /tmp/hacc-memory-bench-native
python3 "$evidence/summarize.py" --oracle /tmp/hacc-memory-bench-native > /tmp/u55c-hbm2-suite-20261129.tsv
cmp "$evidence/summary.tsv" /tmp/u55c-hbm2-suite-20261129.tsv
```

The [summary](summary.tsv) validates the order, the expected launch matrix,
the seed, the logical access counts and agreement between each CSV and
host log. The sweep includes 21 short launches (257 iterations) and 198
long launches (16,384 iterations). The table below shows the range of
three-seed medians across long-run configurations. The normalization is
kernel cycles per logical C access. It counts two accesses per mixed
iteration and four per `read4` iteration.

| Mode | Cycles per logical access | Observed pattern |
| --- | ---: | --- |
| Repeat | 27.86 | Stable with the configured buffer sizes. |
| Chase | 30.00–31.59 | The individual 1 MiB runs span 30.04–32.46 cycles. Each seed also changes the ring. |
| Stride | 27.86–30.00 | Stride 1024 words reaches about 30 cycles at 256 KiB and 1 MiB. |
| Word write | 20.00 | Identical aggregate cycles to byte write across all long cases. |
| Byte write | 20.00 | Checksum and full readback passed, including untouched bytes. |
| Mixed | 24.38–26.59 | Costs increase for some layouts of the two regions. |
| Read4 | 27.86–32.50 | Cost per read increases when the four regions are farther apart. |

Drain completion was one cycle after core completion in all 226 launches.
The wrapper publishes drain completion after a separate completion boundary.
The counters give kernel-level elapsed time. Attribution to the controller,
AXI occupancy, burst lengths and physical write strobes requires synchronized
traces. The fixed allocation, one HBM bank and three seeds limit the scope
of these observations. Temperature and independent refresh-phase traces
were unavailable in this capture.

### Address-pattern effects

The following medians use 16,384 iterations per launch. Each cell reports
cycles per logical read. The stride-zero comparison visits one fixed word
in `stride` and four fixed words in `read4`, with one word per region.

| Allocated buffer | Read4 region spacing | Stride 0 | Read4 stride 0 | Read4 cost increase |
| --- | ---: | ---: | ---: | ---: |
| 16 KiB | 4 KiB | 27.86 | 27.86 | <0.01% |
| 256 KiB | 64 KiB | 27.86 | 32.50 | 16.66% |
| 1 MiB | 256 KiB | 27.86 | 32.50 | 16.67% |

The `read4` penalty persists with stride zero, where the number of
distinct words remains four at every allocation size. The spacing
between the regions is therefore an important variable to preserve
when recreating these runs. With stride 31, the extra cost per read
is 2.18% at 16 KiB and about 16.21% at 256 KiB and 1 MiB.

In single-region `stride`, offsets wrap modulo the number of words.
A stride of 1,024 words therefore visits only 4, 64 or 256 words as
the allocation grows. Strides 1 and 31 visit 4,096, 16,384 or 16,384
words within the same 16,384 iterations. The larger allocations at
stride 1,024 cost about 30 cycles per access, against 27.86–27.93
for strides 0, 1 and 31. Report the logical addresses or footprint
alongside the allocation size when comparing these cases.

Outside `chase`, the largest within-configuration spread across the
three seeds was 0.024% of the median in the long sweep. At 1 MiB, the
three `chase` launches took 30.04, 31.59 and 32.46 cycles per access.
The seeds change the pointer ring, so this spread also includes a
change in access order. A repeated fixed ring is needed to estimate
same-workload run-to-run variation.

The first paired AXI captures can use `stride` and `read4` at stride
zero with 16 KiB and 256 KiB. At the kernel and controller boundaries,
record AR and R handshakes and track outstanding reads on a common
timebase. The same captures can distinguish a cost at the controller
interface from extra time between the two observation points.
