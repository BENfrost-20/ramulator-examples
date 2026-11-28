# U280 DDR4 VCS and Ramulator 2.1 comparison

Ferrandi run on 27 November 2026. Both replays completed 1,000 reads with
the deployed fixed-address RTL, a 100 MHz kernel clock and 292 warm-up
cycles. The hardware data pool three 1,000-read HACC legacy-01 captures
from 24 November 2026.

- [VCS AXI timestamps](vcs-latencies.csv)
- [Ramulator 2.1 AXI timestamps](../alveo-ramulator21-ferrandi-20261127/runs/ddr4-xci-matched-2400/phase-292/latencies.csv).
  The timed replay reproduced this trace byte for byte.
- [Hardware capture 1](../spaced_reads_u280_ddr_legacy01_run1_20261124.csv),
  [capture 2](../spaced_reads_u280_ddr_legacy01_run2_20261124.csv) and
  [capture 3](../spaced_reads_u280_ddr_legacy01_run3_20261124.csv).
- [Latency quantiles and median-aligned CDF differences](comparison.tsv)
  and [wall-clock timings](timings.tsv).

VCS is closer to hardware in both median latency and distribution shape
for this workload. The aligned maximum CDF gap is 7.40 percentage points
for VCS and 32.20 for Ramulator 2.1. VCS uses the deployed DDR4 IP
configuration with the vendor Micron RDIMM model and a simulation AXI
bridge. See the [replay driver](../../spaced_reads/u280_ddr_vcs/README.md)
for the remaining shell and preload differences.

Ferrandi artifacts are under `$HOME/thesis/u280-ddr-vcs.rAyd0b`.
`vcs-ready/export/vcs` contains the VCS logs and `driver-check.5iAfAn/run`
contains the timed Verilator and Ramulator replay. The hardware link
timing was recovered from the successful Vitis log. The hardware runtime
comes from the kernel timestamps in the archived traces.

## DDR4 configuration audit

The XCI and Ramulator profile agree on the 833 ps DRAM clock period,
BL8, CL 17, CWL 12, tRCD 17, tRP 17, tRAS 39, tRFC 421 and tREFI 9363.
The model has one rank of 8 Gbit ×4 devices and a 64-bit payload channel.
The emitted Ramulator refresh commands have a median interval of 7.799 µs.
The hardware and VCS slow-read windows also recur at approximately 7.8 µs.

Correlating each kernel request with its DRAM commands at phase 292
found 322 open-row hits at 3 kernel cycles, 628 reads needing ACT at
5 cycles and 50 refresh-overlapping reads at 6–40 cycles. The bridge
accepts each read one kernel cycle after AR. The controller then issues
RD after one DRAM tick for a hit or 18 ticks when ACT is required. The
callback follows RD by 21 ticks for all 1,000 requests.

The XCI has both `AutoPrecharge=false` and
`AUTO_AP_COL_A3=true`. In the generated AMD controller,
`AUTO_AP_COL_A3=ON` selects the decoded column bit 3. The probe offset
0x100 maps to that bit. All 24 user read windows in the
[instrumented VCS replay](vcs-pin-read-24.txt) contained exactly one
DDR command with A10 set, meaning read with auto-precharge. The log also
contains 96 reads with A10 clear outside those windows. AMD documents
periodic PHY reads that use the last address when the controller is idle.
[AMD PG150 autoprecharge](https://docs.amd.com/r/en-US/pg150-ultrascale-memory-ip/Autoprecharge) ·
[AMD PG150 periodic reads](https://docs.amd.com/r/en-US/pg150-ultrascale-memory-ip/Periodic-Reads)

| Ramulator diagnostic | P50 | P95 | P99 | Median-aligned maximum CDF gap |
| --- | ---: | ---: | ---: | ---: |
| Open-row baseline, phase 292 | 5 | 5 | 31 | 32.20 pp |
| Close after one access, phase 292 | 5 | 8 | 33 | 10.37 pp |
| Refresh disabled, diagnostic only | 3 | 3 | 3 | 15.77 pp |

The close-after-one diagnostic issues a separate PREpb after each access.
It isolates row closure for this single address. The deployed controller
selects closure from the address and also issues PHY maintenance reads.
Both features matter for any generalized model of this DDR4 controller.

A replay using the DDR aperture and offset 0x100 with the same generic
Ramulator mapper reproduced the phase-292 AXI trace byte for byte.
Warm-ups spanning the full DDR4 refresh period (0, 97, 195, 292, 390, 585
and 779 kernel cycles) gave 32.2–32.9 pp with the open-row policy. These
diagnostics used temporary profiles and left the archived baseline intact.
Ferrandi diagnostic files are in `config-audit.5Zj6j0` within the run.

## PHY tracking sensitivity

The A/B experiment uses the same DDR4 timing profile and issues RDA for
all 1,000 probe reads at offset 0x100. It injects zero, one or two
tracking reads per 1 µs directly into Ramulator, downstream of the
probe AXI bridge. Tracking requests use a separate source ID and RD
without auto-precharge. Their responses are excluded from the probe
latencies. The experiment uses the Ramulator scheduler and fixed
injection intervals. It estimates sensitivity rather than reproducing
the AMD arbitration rules.

The 45 runs cover five refresh offsets. Each tracking rate includes
four tracking phases per refresh offset, and the tracking-off case runs
once per refresh offset. The median of the hardware-aligned maximum CDF
gap changes from 10.97 pp with tracking off to 7.77 pp for either tracking
rate. The absolute median changes from 5 to 3 kernel cycles. With tracking
off, every probe read issues ACT. With tracking enabled, 63–85 probe reads
issue ACT. The measured hardware median is 28 cycles.

- [Per-run quantiles and DRAM command counts](phy-ab.tsv)
- [Per-run AXI and DRAM command traces](phy-ab-traces.tar.gz)
- [Latency curves for the tracking sensitivity experiment](phy-tracking-cdf.pdf)

The isolated Ferrandi experiment is stored under
`$HOME/thesis/u280-ddr-vcs.rAyd0b/phy-ab.7JgiLB`. The shipped DDR4 profile
and main replay retain the original baseline.
