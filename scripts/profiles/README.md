# Canonical calibrated memory profiles

There are exactly two default memory profiles, selected by `--memory`:

| Profile | Targets | DRAM/controller | Forward/return ns (read; write) | Reference bookings |
|---|---|---|---|---|
| `hbm` | xcu280/hbm, xcu55c/hbm | HBM2 / HBM12; tCK 1111 ps | 43.329 / 176.649; 64.438 / 82.214 | 100939 |
| `ddr` | xcu280/ddr, xcu250/ddr | DDR4 / GenericDDR + ClosedCAP(1); tCK 833 ps | 89.964 / 169.932; 133.280 / 83.300 | 101050, 101023 |

YAML files are byte-for-byte copies of `fork/main` at
`validation/native-dram-clock-20261211/inputs/u280-{hbm,ddr}/ramulator.yaml`.
The U55C HBM YAML is identical. The U250 DDR YAML differs only in introductory
comments; geometry, timing and controller settings are identical.

XML delay/clock values are taken from the corresponding
`profiles/current/u280-{hbm,ddr}.xml` in that same Git ref, and agree with the
U55C/U250 records. Shared identities name the memory type rather than a specific
board. The source records have `status="experimental"`; these canonical records
retain that status rather than inventing the additional evidence needed for a
formally signed-off calibration. Controller/timing choices are empirical.

Both accelerator and AXI frontend clocks are 100 MHz. A different effective
`--period-ns` requires an explicitly compatible `--calibration` record; the runner
fails on a clock mismatch. `--config` overrides the memory YAML independently;
its hash is always recorded, so changing a model never preserves a false model
identity. Profiles are not discovered from installed compiler presets.

Transport resolution follows the pinned PandA-bambu native backend: exact
nonnegative decimal ns -> ceil(integer fs) -> ceil(DRAM ticks). The canonical
HBM tick delays are read 39/159 and write 58/74; DDR tick delays are read 108/204
and write 160/100. Forward delays run before enqueue; return delays run after
read completion or final write enqueue. They are not accelerator-cycle delays.
