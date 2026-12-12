# Reference hardware and HACC nodes

New Alveo builds and calibration use [Vivado/Vitis 2022.2](../TOOLCHAIN.md) on U55C, U280 and U250.

Use these records to select a node, match the Vitis platform to its shell and
set up comparable memory experiments. Each record identifies the source of the
board specifications, node observations and application measurements.

| Board | HACC experiment node inspected | On-card memory | Experiment evidence |
| --- | --- | --- | --- |
| Alveo U250 (`xcu250`) | [`hacc-legacy-02`](hacc-legacy-02.md#alveo-u250) | Four DDR4-2400 banks, 16 GiB each | Shell and interface identified |
| Alveo U280 (`xcu280`) | `hacc-legacy-01` and [`hacc-legacy-02`](hacc-legacy-02.md#alveo-u280) | Two DDR4-2400 banks, 16 GiB each, and 8 GiB HBM2 | [1,000-read HBM probe replicated on both nodes](../hbm_reference/PROBE.md#u280-hbm-measurements-on-hacc) |
| Alveo U55C (`xcu55c`) | [`hacc-u55c-08`](hacc-u55c-08.md) | 16 GiB HBM2 | One-word probe measured on `HBM[0]` |
| Alveo U55C (`xcu55c`) | [`hacc-u55c-12`](hacc-u55c-12.md) | 16 GiB HBM2 | One-word probe reproduced on `HBM[0]` |

ETH lists both `hacc-legacy-01` and `hacc-legacy-02` as hosting a U250 and a
U280. Recheck PCI addresses and software versions on the node reserved for the
next run. Use the ETH VPN and the [HACC booking system](https://github.com/fpgasystems/hacc/blob/main/docs/booking-system.md)
for experiment-node access. The hardware inventory and address conventions
come from the [ETH HACC topology](https://github.com/fpgasystems/hacc/blob/main/docs/topology.md)
and [access guide](https://github.com/fpgasystems/hacc#accessing-hacc).

## Build and runtime configuration

The historical U55C image below was built on `ferrandi-1` with Vivado/Vitis 2024.2.
The [HACC deployment guide](../HACC.md) covers build, transfer and host
compilation. Its [site configuration example](../deploy.env.example) uses
`hacc-build-01.inf.ethz.ch` for staging. Use the experiment node's XRT version
when selecting or building the host executable.

The executable settings live in the [Bambu board registry](../../boards.json)
and the [FPGA deployment profiles](../profiles/boards.json). The Bambu goal
period, the Vitis requested and achieved accelerator clocks, and the shell's
memory interface clock are separate values. Keep the exact Ramulator YAML and
AMD model configuration with each simulation.

## Capture a new observation

From the Mac, record the reserved node's live state before programming a
bundle. The snapshot includes the timestamp and booking, PCI addresses and
bound drivers, interface UUIDs, and each XRT card's platform. It is saved
under `.fpga/hacc-node-inventory/booking-<booking>/`.

```bash
HACC_USER=your_eth_username bash fpga/hardware/record-hacc-node.sh hacc-u55c-01 100939
```

The PCI inventory and driver can change on the same node between bookings.
For example, `hacc-u55c-01` exposed a Vitis-compatible U55C in
[booking 99820](../calibration/results/u55c-hbm2-suite-20261129/README.md).
At the start of booking 100939, PCI function `0000:c4:00.0` used
`coyote_driver` and the XRT inventory was empty. The bundle requires the
Vitis shell and the application interface UUID in its manifest. Use the
live inventory for that check. Treat prior node observations as historical
evidence. Record another snapshot after restoring the Vitis workflow.
[HACC workflow and reset terminology](https://github.com/fpgasystems/hacc/blob/main/docs/terminology.md)

HACC provides `hdev program revert` to restore the XRT shell on a selected
device. Check the device index and Vivado release on the reserved node
before using it. If the node denies the operation, record the error alongside
the inventory and ask HACC support to restore the Vitis workflow.
[HACC revert command](https://github.com/fpgasystems/hdev/blob/main/cli/program/revert.sh)

On the reserved node, use the user-function PCI address from the XRT
inventory to inspect the memory report. The report depends on the resident
`xclbin`.
[ETH cluster access](https://github.com/fpgasystems/hacc#accessing-hacc) ·
[XRT examine reference](https://xilinx.github.io/XRT/2023.2/html/xbutil.html#xbutil-examine)

```bash
hostname -f
xrt_root=/opt/xilinx/xrt
export LD_LIBRARY_PATH="$xrt_root/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
xrt_tool="$xrt_root/bin/xrt-smi"
[[ -x "$xrt_tool" ]] || xrt_tool="$xrt_root/bin/xbutil"
"$xrt_tool" examine
read -r -p 'User-function BDF from the inventory: ' bdf
"$xrt_tool" examine -d "$bdf" -r platform
"$xrt_tool" examine -d "$bdf" -r memory
```

On the build host, set `xpfm` and `xclbin` to the absolute paths of the
selected files. The development platform report describes linkable memory
resources and clocks. The application image report gives its actual
connectivity and clock metadata.
[AMD platforminfo](https://docs.amd.com/r/2023.2-English/ug1393-vitis-application-acceleration/platforminfo-Utility) ·
[XRT xclbinutil](https://xilinx.github.io/XRT/2023.1/html/xclbintools.html)

```bash
platforminfo --platform "$xpfm"
xclbinutil --input "$xclbin" --info
sha256sum -- "$xpfm" "$xclbin"
```

Keep the observation date, node, board and BDF, OS, XRT build, shell VBNV
and UUIDs with the run evidence. Record the `.xpfm` and `.xclbin` hashes, the
kernel-port-to-bank mapping, actual clock domains and BO placement or address
offsets when available. For timing comparisons, also record the kernel/RTL
revision, input, repetition, resident-image or reprogramming state, and the
precise start and end events. Attach model/tool versions and configuration
hashes for the simulation runs being compared. Use the
[platform receipt example](../profiles/receipt.example.json) when registering a
development platform for the deployment flow.
