# Kernel and memory AXI trace

## U55C and U280 HBM[0] with kernel XRT trace and A/C ILA

Vitis 2022.2 skips native memory-side profiling on this HBM platform and
rejects FIFO trace offload. Use kernel-port XRT trace, trace offload to
`HBM[1]`, and the A/C ILA taps for observation of the kernel port and HBM
controller ingress. Keep the benchmark mapped to `HBM[0]`.

```bash
export FPGA_BENCHMARK_PREPARED=/absolute/path/to/verified/u55c/prepared
export FPGA_BENCHMARK_TARGET=u55c
export FPGA_BENCHMARK_ILA_AC=1
export FPGA_BENCHMARK_PROFILE_TRACE_A=1
unset FPGA_BENCHMARK_IP_CACHE
bash fpga/calibration/benchmark/build-hacc.sh "$HOME/ramcal-xrt-trace-bundles"
```

For U280 HBM, use the matching U280 XO and set
`FPGA_BENCHMARK_TARGET=u280-hbm`. Both variants reuse the packaged XO
with fresh OOC synthesis. The bundle requires
a trace-enabled kernel monitor in the debug layout and both ILA probe
bindings. Use the [ILA acquisition procedure](../ila/README.md) to record
a short launch. This image has one XRT AXI endpoint. Absolute A/C delays
require a separately qualified alignment of the two ILA timebases.

## U250 DDR[0] with kernel XRT trace and A/C ILA

Use the verified U250 XO, set `FPGA_BENCHMARK_TARGET=u250-ddr`, and select
`FPGA_BENCHMARK_ILA_AC=1` and `FPGA_BENCHMARK_PROFILE_TRACE_A=1`. Leave
the IP cache unset to run both ILA synthesis hooks. The launcher routes
trace offload to `DDR[1]` and restores the generated AMD ILA v6.2 XDC
scoped to the imported A/C cores. Vivado 2022.2 reports the native DDR
ingress monitor as counters-only on the observed U250 link. The combined
image uses the ILA probes for A/C observations.

## U250 and U280 DDR[0] native XRT A/C trace

```bash
export FPGA_BENCHMARK_PREPARED=/absolute/path/to/verified/u250/prepared
export FPGA_BENCHMARK_TARGET=u250-ddr
export FPGA_BENCHMARK_PROFILE_TRACE_AC=1
bash fpga/calibration/benchmark/build-hacc.sh "$HOME/ramcal-xrt-trace-bundles"
```

For U280 DDR, use the matching U280 XO and set
`FPGA_BENCHMARK_TARGET=u280-ddr`. U280 DDR uses `DDR[1]` for trace offload.

These experimental builds request trace at the kernel port and at DDR[0].
It checks both trace-enable flags and saves the routed AXI net peers.
Confirm that the memory monitor is on the controller ingress. The U250 pre-route
hook retries the two previously conflicted dynamic clock nets where they
are mutable. The routed timing and routing checks still apply.

## First native two-monitor acquisition on the reserved legacy node

Transfer the bundle through shared HACC storage as for the other images.
Extract it into a fresh directory, examine the node inventory, and select the
reserved user PCI function. Each invocation checks bundle hashes, shell and
interface UUID, then runs the existing benchmark oracle and saves the XRT
device timeline alongside the host CSV and device identity.

```bash
bash capture.sh "$bdf" repeat 4
bash capture.sh "$bdf" word-write 4
```

For each run, inspect the lanes and counts with the bundled parser.

```bash
python3 paired.py manifest.json /path/to/xrt-repeat.capture
```

Capture one launch per process. Initially keep one outstanding transaction,
a short trace, and a single AXI beat at each endpoint. The memory monitor
may see host preload and readback traffic. Those transfers happen outside
the kernel launch. The parser filters that traffic and checks that the
remaining read and write counts agree with the host oracle.

## Qualify directional timing

For the specific xclbin UUID, first verify all of the following.

- Routed connections place the two monitor probes at the kernel AXI port and
  the DDR4 controller's actual user AXI port, before and after the interconnect.
  Check the monitored nets as well as both monitor clocks.
- An independent timing reference bounds the relative offset and uncertainty
  of the two XRT event lanes. A common time unit in the VTF header documents
  serialization, while this check qualifies relative timing at the taps.
- The start and end events map to the intended AXI events on both sides.
  Confirm the read initiation and response events and the write initiation
  and response events. XRT emits transaction intervals and can synthesize
  endpoints when events are missing. Review diagnostics and reconcile the
  interval counts against the isolated host launches. Separate AW and W
  timing requires explicit channel-level probes.

Record the evidence as JSON. Use the actual UUID, monitor names, topology
hash, offset and positive uncertainty from the qualified image. The time
offset is what must be *added* to C's timestamps to put them on A's timebase.
The uncertainty should include residual monitor skew and timestamp resolution.

```json
{
  "xclbin_uuid": "<manifest xclbin UUID>",
  "topology_sha256": "<manifest topology hash>",
  "kernel_monitor": "<kernel AIM name>",
  "memory_ingress_monitor": "<qualified DDR AIM name>",
  "topology_evidence": "<routed net evidence>",
  "alignment_evidence": "<independent common-reference measurement>",
  "read_events": "<read start/end definitions confirmed at both taps>",
  "write_events": "<write start/end definitions confirmed at both taps>",
  "c_to_a_time_offset_ns": "<measured offset>",
  "uncertainty_ns": "<measured error bound>"
}
```

```bash
python3 paired.py manifest.json /path/to/xrt-repeat.capture \
  --qualification qualification.json > paired.csv
```

The CSV reports request propagation A→C, local C and A intervals, and
response propagation C→A. These boundaries end at the DDR4 controller's AXI
interface and include its service in the local C interval. Identifying
internal DRAM command timing requires separate controller evidence.

AMD references: [Vitis 2022.2 profiling options](https://docs.amd.com/r/2022.2-English/ug1393-vitis-application-acceleration/profile-Options)
and [device trace runtime settings](https://docs.amd.com/r/2022.2-English/ug1393-vitis-application-acceleration/xrt.ini-File).
