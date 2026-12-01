# HACC execution for the portable memory benchmark

These scripts stage the six exported benchmark bundles, run the host on the
reserved FPGA, collect ILA captures and return the full run archive. Run the
Mac driver from any directory. It uploads the companion node script as part of
staging.

The defaults target the 30 November 2026 campaign. Use `HACC_CAMPAIGN` for a new
run directory when repeating the campaign. Set `HACC_USER` to your ETH account.
The driver reads bundles from `~/Downloads/ferrandi-hacc-bundles` unless
`HACC_BUNDLES` specifies another directory.

| Reserved node | Target names |
| --- | --- |
| `hacc-legacy-01` (U280) | `u280-hbm-base`, `u280-hbm-ila`, `u280-ddr-base`, `u280-ddr-ila` |
| `hacc-u55c-01` (U55C) | `u55c-hbm-base`, `u55c-hbm-ila` |

## Stage and run

With the ETH VPN connected, set your account and stage the downloaded archives
from the repository root.

```bash
export HACC_USER=your_eth_username
driver=fpga/calibration/benchmark/hacc/hacc-mac.sh
bash "$driver" stage
```

Use `bash "$driver" refresh` when the campaign is already staged and only the
runner needs an update. During the booking, run each target on its assigned
node. Keep runs on the same card sequential. Set `HACC_BOOKING` to record the
booking ID in the run metadata.

```bash
bash "$driver" run u280-hbm-base
bash "$driver" run u280-hbm-ila
```

The runner matches the application interface UUID against the management PCI
functions and verifies the shell of the corresponding user function. It then
compiles the small XRT host, runs 7 smoke launches and runs 219 sweep launches.
`inventory NODE` prints the node's XRT inventory. If several devices match the
same bundle, `run TARGET BDF` accepts the selected user-function address and
performs the same compatibility checks.

## Capture and collect

After the sweep on an ILA image, run `trace ILA_TARGET` in one terminal and wait
for `RAMCAL_TRACE_READY`. In a second terminal, set `HACC_HW_SERVER` and
`HACC_HW_DEVICE` to the hardware server and device for the reserved card, then
run `ila ILA_TARGET`. Enter `go` in the first terminal after the second prints
`RAMCAL_ILAS_ARMED`. See the [ILA guide](../ila/README.md) for capture details
and analysis limits. Set `HACC_VIVADO` when Vivado 2022.2 is outside the node's
default PATH.

After the runs and captures end, retrieve the complete archive from the HACC
shared home.

```bash
archive="$(bash "$driver" collect)"
```

The driver saves the archive and its checksum in
`~/Downloads/hacc-ramcal-results`. Set `HACC_RESULTS_DIR` to
`"$PWD/.fpga/hacc-ramcal-results"` to use the repository's ignored build
directory. To forward the archive, switch to the Ferrandi VPN, set
`HACC_FERRANDI_SSH` to the Ferrandi SSH destination and run
`bash "$driver" send-ferrandi "$archive"`.

Keep full run archives, binaries, and machine-local credentials outside the
tracked tree. The [campaign results](../../results/) directory holds selected
analysis and provenance for publication with the benchmark.
