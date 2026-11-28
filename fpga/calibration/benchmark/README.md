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

## Integration with the probe

Synthesize `memory_benchmark.c` as the HLS top with `memory_benchmark.h` in
its source directory. Expose the scalar arguments through the generated control
interface. Use [Vivado/Vitis 2022.2](../../TOOLCHAIN.md) and the U55C memory binding.
Use the hardware host to preload the guarded input, arm the
recorder, launch one mode, drain, export the trace and read back the guarded
buffer. The native test executable has no XRT dependency. Accelerator launch,
aligned windows, pacing and timestamps belong to the hardware integration.

Begin with the repeated-read and word-write modes for isolated low-load
measurements. Verify the emitted AXI shape, including the realized number of
outstanding requests. Then exercise the other modes at longer operation
counts. Compare A and C traces using the actual address, transfer size, beat
count, mask and response. A 32-bit C store may become part of a wider beat at
C. Qualify `byte-write` by checking WSTRB and readback. Treat `read4` as an
independent-address workload and report concurrency from the captured
occupancy. Burst lengths and outstanding depth depend on the generated AXI
master and the linked adapters.

Use [the pinned Ferrandi Ramulator 2.1](../../TOOLCHAIN.md#ramulator-21) for
memory-model co-simulation. Verify the installed library before the run. Board
timing remains a separate qualification.
