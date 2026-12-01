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

## Build the base, ILA or XRT image on Ferrandi

The launcher builds one image for all seven modes. Verified Bambu produces the
RTL and generation receipt. Preparation adds the wrapper and host ABI. Vivado
2022.2 packages the RTL into an XO, and Vitis 2022.2 links that XO to the
selected shell at a 100 MHz kernel clock. Set `FPGA_BENCHMARK_GENERATION` to
reuse verified Bambu RTL or `FPGA_BENCHMARK_PREPARED` to reuse a packaged XO
and its receipts. Keep the build environment and provenance checks enabled.

| `FPGA_BENCHMARK_TARGET` | Board and memory mapping |
| --- | --- |
| `u55c` (default) | U55C HBM on `HBM[0]` |
| `u280-hbm` | U280 HBM on `HBM[0]` |
| `u280-ddr` | U280 DDR4 on `DDR[0]` |
| `u250-ddr` | U250 DDR4 on `DDR[0]`, fixed platform clock ID 4 |

```bash
export FPGA_BAMBU_SOURCE="$HOME/thesis/PandA-bambu-ferrandi"
export FPGA_TOOLCHAIN_RECEIPT="$HOME/thesis/ramulator-examples/.fpga/site/toolchain-receipt.json"
bash fpga/calibration/benchmark/build-hacc.sh "$HOME/thesis/ramulator-examples/.fpga/deploy"
```

The base image is the default. Set `FPGA_BENCHMARK_ILA_AC=1` for the
[instrumented link and acquisition workflow](ila/README.md). Use a dedicated
2022.2 `FPGA_BENCHMARK_IP_CACHE` for base links. The ILA variant requires
fresh OOC synthesis for the insertion hooks. `FPGA_BENCHMARK_SYNTH_JOBS`
sets the number of concurrent synthesis jobs.

Set `FPGA_BENCHMARK_PROFILE_COUNTERS=1` and `FPGA_BENCHMARK_ILA_AC=0` for
a hardware XRT profiling link. Set `FPGA_BENCHMARK_PREPARED` to an existing
verified packaged XO for the chosen board. The XRT variant accepts a
platform-specific Vivado 2022.2 `FPGA_BENCHMARK_IP_CACHE`. The link requires
an AXI performance monitor on `fpga_kernel_1.m_axi_0` in the xclbin metadata.
The bundle includes `xrt.ini` with `device_counters=true`.

The experimental [XRT trace builds](xrt_trace/README.md) combine kernel-side
XRT trace and A/C ILA on U55C and U280 HBM, or request two native XRT
monitors on U250 and U280 DDR4.
Directional measurements require qualified endpoints and a common timebase.

All variants check the application interface UUID, memory mapping and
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
For an XRT bundle, run the smoke test from its extracted directory with the
bundled `xrt.ini` present. Save the XRT profile report, booking ID and xclbin
UUID. Verify that the report exposes nonzero reads and writes for
`fpga_kernel_1.m_axi_0` consistent with the smoke traffic before a larger run.
These counters characterize the kernel AXI port. The controller ingress
requires the separate A/C ILA workflow.
A timeout can leave the device active. The host retains its buffer until the
node has been recovered.

The CSV reports logical C operations and aggregate core and drain cycles.
Use it to compare workload behavior at the same clock. The [ILA workflow](ila/README.md) captures controller-ingress
activity, actual AXI occupancy and strobes. It uses a separate image with the
same workload and host measurements. Use the
[pinned Ferrandi Ramulator 2.1](../../TOOLCHAIN.md#ramulator-21) for model runs.

See the [campaign analysis](../CAMPAIGN.md#hardware-results) for comparing base and ILA sweeps.
