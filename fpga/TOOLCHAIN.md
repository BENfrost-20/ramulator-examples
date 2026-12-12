# Alveo hardware toolchain

Use **Vivado 2022.2 and Vitis 2022.2** for new U55C, U280, and U250 FPGA
builds and calibration runs. Package and link with this release, use its
generated IP and simulation libraries, and keep its IP cache separate.
Verify the actual tool banners and artifact provenance before starting a
vendor run. Record the release, platform, shell interface, and hashes of
the XO and xclbin in the experiment evidence.

The common release was selected for the HACC U250 4.1 shell
(`xilinx_u250_gen3x16_xdma_4_1_202210_1`). AMD lists its development
package for the Vitis 2022.2 flow, and the repository has a linked U250
DDR4 image and board captures from that setup. The matched U250 xclbin
has application interface `A8880C23-11A2-A42B-5FB7-6899D385ACEE`.
HACC also reports the base interface `807A580E-5F50-7D48-484D-26C2217AA787`.
This is a constraint of the campaign and its installed shell.
[AMD U250 2022.2 downloads](https://www.amd.com/en/support/downloads/alveo-previous-downloads.html/accelerators/alveo/u250.html) ·
[HACC U250 record](hardware/hacc-legacy-02.md#alveo-u250) ·
[matched Alveo builds](hbm_reference/PROBE.md#matched-20222-bitstream-builds)

On Ferrandi, load the tracked [build environment example](build.env.example.sh)
and provide the development platform path for the target board. The U250
platform may be extracted into a private directory and selected with
`FPGA_PLATFORM_XCU250`. A retained XO can be reused if its component metadata
records Vivado 2022.2. For 2022.2 vendor simulation use libraries compiled by
that release and record the actual simulator. AMD's supported versions are
listed in [UG900](https://docs.amd.com/r/2022.2-English/ug900-vivado-logic-simulation/Supported-Simulators).

Earlier 2024.2 images, controller models, and comparison results remain
historical evidence. Their original build and replay commands are available in the
[archived checkout](https://github.com/BENfrost-20/ramulator-examples/tree/6659629ae891e955d93833ca87013bf0cc2b63d9). Bambu, Verilator and board-side
XRT have their own recorded versions.

## Ramulator 2.1

New Bambu/MDPI co-simulations and standalone replays use Ferrandi Ramulator
**2.1** at `3fec8f1cbddf75f4005426fd206342096612d100`. The
[dependency manifest](toolchain.json) records the source pin and the verified
Ferrandi installation fingerprint. The pinned build writes
`ramulator-receipt.json` in its install prefix. A separate
`FPGA_RAMULATOR_RECEIPT` can identify another build of the same pin.

Before starting a simulator, verify the library and its loader alias:

```bash
export RAMULATOR2_DIR="$HOME/thesis/toolchain-ramulator21-dca0351/ramulator-install"
python3 -B -m tools.ramulator
```

Use the [archived toolchain bootstrap](https://github.com/BENfrost-20/ramulator-examples/tree/af5862442fa018ff9acb5c652e1e129287b1f063/fpga/hbm_reference/spaced_reads/ramulator/ramulator21/README.md)
to reuse the verified installation or build it in a fresh workspace.
New execution rejects Ramulator 2.0, unknown library fingerprints and
mismatches between the linker file and runtime alias. Ramulator 2.0 traces,
profiles and results remain historical evidence. Use the archived revision
for the old diagnostics, including the U280 three-pattern locality replay.
The hardware acquisition recipes and offline comparison tools are independent
of the Ramulator release.
