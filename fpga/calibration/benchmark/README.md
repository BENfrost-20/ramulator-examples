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

## Unified build and capture

Use [the unified scripts](../../../scripts/README.md) to build the base image
or add `--ila` for the [single-ILA shared-timebase suite](ila_single/README.md).
All seven modes use one image per target. Supported targets are U280 HBM,
U55C HBM, U280 DDR and U250 DDR. New FPGA images require Vivado/Vitis 2022.2.

The legacy calibration launchers are retired. Non-ILA runs continue through
`scripts/hacc_run.sh run`; simulations and vendor simulation use their existing
unified commands.
