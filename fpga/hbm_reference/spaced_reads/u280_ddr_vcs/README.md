# U280 DDR4 fixed-address replay

> Historical reference. Run the commands on the [archived checkout](https://github.com/BENfrost-20/ramulator-examples/blob/af5862442fa018ff9acb5c652e1e129287b1f063/fpga/hbm_reference/spaced_reads/u280_ddr_vcs/README.md), which contains the original sources.

New exports use [Vivado 2022.2](../../../TOOLCHAIN.md). Set `VCS_LIB_MAP`
to a library directory generated with that release and containing
`vivado-release.txt`. The archived comparison retains its original
library provenance. The Ramulator replay verifies the pinned 2.1 installation
before compiling Verilator. Set `RAMULATOR2_DIR` to override the default prefix.

This test uses the 1,000-read probe already deployed on U280 DDR[0].
It measures AR-to-R at the kernel AXI interface at 100 MHz. The hardware
reference consists of three captures on hacc-legacy-01 in `evidence/`.
The two simulations use 292 warm-up kernel cycles. Their initial
controller states and absolute refresh phases can differ.

The VCS path imports an unmodified copy of the DDR4 XCI from the
hardware link, checks its SHA-256 and generates the Vivado 2022.2 example
design. The example keeps the vendor controller, PHY and Micron RDIMM
model. The probe replaces the example's traffic generator. Its
single-request bridge crosses from 100 MHz to the DDR4 UI clock and
converts each probing read into a 512-bit controller read. This bridge
approximates the U280 shell. The VCS run reuses the installed primitive
simulation libraries and performs no FPGA synthesis or hardware link.
The hardware reference preloads 64 KiB through XRT. The VCS testbench
preloads one 64-byte line at controller offset 0x100.

The Verilator path uses the same kernel RTL and the installed Ramulator
2.1 library with the existing XCI-matched DDR4-2400 profile. The model
uses the replay's simple AXI interface and generic DDR scheduler.

## Reproduce on Ferrandi

Run from the repository root. `link` is the successful hardware link
directory recorded in the [controller reference](../u280_ddr_controller/README.md).

```bash
driver=fpga/hbm_reference/spaced_reads/u280_ddr_vcs
work=$(mktemp -d "$HOME/thesis/u280-ddr-vcs.XXXXXX")
xci=$(find "$link" -name bd_b35e_ddr4_mem00_0.xci -print -quit)
board="$link/temp/link/vivado/vpl/.local/hw_platform/board"
bash "$driver/ferrandi.sh" "$xci" "$board" "$work/vcs"
bash "$driver/ramulator_ferrandi.sh" "$work/ramulator"
```

The VCS driver records wall time for example generation and simulation
export under `$work/vcs`. The export directory `export/vcs` contains
compile, elaboration and simulation times and the per-read CSV.
The Verilator driver records build and simulation times, input hashes
and its per-read CSV under `$work/ramulator`. The measured build times
assume the corresponding toolchains and primitive libraries are
already installed.

The [completed Ferrandi comparison](../../evidence/u280-ddr4-vcs-ferrandi-20261127/README.md)
preserves the new VCS trace and measured timings.
