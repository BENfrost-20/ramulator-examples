# Portable memory benchmark

The single HLS top is `memory_benchmark`. The hardware calls it with a runtime
mode, buffer, word count, operation count, stride and seed. The same image can
run each mode in its own measurement window. The native test program's `all`
selector uses the same entry point for every mode and reinitializes the buffer
between calls. Return values and full memory contents are checked against a
scalar oracle, including both 64-byte guards and unchanged byte lanes.

| Mode | Logical traffic per iteration |
| --- | --- |
| `repeat` | One read of a fixed word |
| `chase` | One read with the next address taken from the response |
| `stride` | One read at the requested stride, wrapping inside the buffer |
| `word-write` | One 32-bit write with a deterministic value |
| `byte-write` | One byte store with a rotating byte lane |
| `mixed` | One read and one word write in distinct halves of the same buffer |
| `read4` | Four individually addressed reads in distinct quarters |

The stride is in words. A stride of 1 visits contiguous words, odd strides
visit every word of the addressed power-of-two region, and zero repeats an
address. Choose patterns and allocations for the target deployment. Physical
row and bank names require the backend's verified address map.

## Native verification

From this directory:

```bash
cc -std=c11 -O2 -Wall -Wextra -Werror -Wno-unknown-pragmas \
  memory_benchmark.c test_memory_benchmark.c -o memory-bench
./memory-bench --self-test
./memory-bench all 262144 100000 31 12345
```

The final command uses one MiB per guarded test buffer, plus guards. Output
counts describe C-level operations and are suitable as oracle inputs. The host
test requires a little-endian machine for the byte-lane check.

## Build the single-ILA suite on Ferrandi

[Build and capture the single-ILA suite](ila_single/README.md) to collect native
controller timestamps for all seven modes. One image covers all modes on a
given target.

| `FPGA_BENCHMARK_TARGET` | Board and memory mapping |
| --- | --- |
| `u55c` (default) | U55C HBM on `HBM[0]` |
| `u280-hbm` | U280 HBM on `HBM[0]` |
| `u280-ddr` | U280 DDR4 on `DDR[0]` |
| `u250-ddr` | U250 DDR4 on `DDR[0]`, fixed platform clock ID 4 |

For a packaging-only build, set `FPGA_BENCHMARK_ILA_SINGLE=0` and
`FPGA_BENCHMARK_PACKAGE_ONLY=1`. Set `FPGA_BENCHMARK_GENERATION` to reuse
verified Bambu RTL or `FPGA_BENCHMARK_PREPARED` to reuse a verified XO.
Single-ILA links use fresh synthesis. `FPGA_BENCHMARK_SYNTH_JOBS` sets the
number of concurrent synthesis jobs.

The launcher checks the application interface UUID, memory mapping and
clocks. The [post-routing Tcl check](../../tcl/check_implementation.tcl)
requires nonnegative setup and hold slack and no unrouted nets. It writes
the timing, routing and DRC reports. The launcher prints its work directory
and reports the checksummed archive as `HACC bundle:` after validation.
See the [Ferrandi-to-HACC guide](../../HACC.md) for deployment.

## Run the campaign on HACC

Extract into a fresh directory on shared storage. Verify `SHA256SUMS`, source
XRT and build the included host with `python3 build.py`. On the reserved node,
compare `xrt-smi examine` with the bundle manifest. The expected U55C shell is
`xilinx_u55c_gen3x16_xdma_base_3` and the application interface UUID is
`b7ac1abe-1e3e-1cb6-86d5-a81232452676`.

```bash
read -r -p 'BDF of the reserved U55C: ' bdf
env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" smoke 1 smoke.csv
env -u XCL_EMULATION_MODE ./host fpga_kernel.xclbin "$bdf" sweep 3 sweep.csv
```

The smoke run launches seven cases. The sweep begins with those cases and
covers three buffer sizes and up to four stride settings, for 73 scenarios per
repetition. It reloads the initial buffer for each launch and checks the returned
checksum, AXI response status, complete buffer and both guards after drain.
Keep the CSVs, bundle manifest, host output and node report with the results.
A timeout can leave the device active. The host retains its buffer until the
node has been recovered.

The CSV reports logical C operations and aggregate core and drain cycles.
Use it to compare workload behavior at the same clock. The [ILA workflow](ila/README.md) captures controller-ingress
activity, actual AXI occupancy and strobes. It uses a separate image with the
same workload and host measurements. Use the
[pinned Ferrandi Ramulator 2.1](../../TOOLCHAIN.md#ramulator-21) for model runs.

See the [campaign analysis](../CAMPAIGN.md#hardware-results) for comparing base and ILA sweeps.
