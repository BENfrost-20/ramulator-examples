# Three-master Bambu vector-add with AMD HBM and VCS

> Historical reference. Run the commands on the [archived checkout](https://github.com/BENfrost-20/ramulator-examples/blob/af5862442fa018ff9acb5c652e1e129287b1f063/fpga/hbm_reference/README.md), which contains the original sources.

This document records a historical Vivado 2024.2 experiment. Current Alveo
builds and calibration use [Vivado/Vitis 2022.2](../TOOLCHAIN.md).
The [archived Vivado/VCS workflow](https://github.com/BENfrost-20/ramulator-examples/tree/6659629ae891e955d93833ca87013bf0cc2b63d9/fpga/hbm_reference) includes the original build and replay commands.

This source checkpoint preserves the functionally passing smoke reference from
17 November 2026. It uses the same vector_add RTL as the Bambu-Ramulator baseline:
three AXI4 masters, 32-bit data, 64-bit addresses and 6-bit IDs. SmartConnect
connects these plus an idle-during-measurement loader to one AXI3 HBM interface
with 256-bit data and 34-bit addresses.

This is a standalone behavioral VCS reference, separate from the older FPGA
deployment/probe helpers in the parent directory. It is not a board deployment
or a validated performance-equivalence result.

The [single-port U55C probe comparison](PROBE.md) documents the separate
one-word Bambu, Ramulator, VCS and HACC runs.

## Included files

- `config/` records the HBM XCI, case and source hashes, software revisions and Bambu patch.
- `evidence/` contains recorded results and selected logs.

## Recorded functional result

Both launches passed the C=A+B oracle, input-preservation checks, guard words and
16-read/8-write traffic counts. Start-to-done and AXI-response completion were
601/601 cycles and 634/634 cycles at 10 ns per kernel cycle (6.01 and 6.34 us).
Initialization, loader writes and checking reads are outside these measurements.

The explicit case-specific adapter converts one 4-byte access to one aligned
32-byte HBM beat. It retains SmartConnect WDATA/WSTRB and returns the complete
read line for word selection. Native IDs are zero and checked. USER and omitted
sidebands are asserted for this exact DUT. This is not a generic burst or MMIO
adapter and does not add another registered pipeline stage.

Repeated tCHmax and IEEE1500 warnings also occur in the original AMD example;
their causes are unresolved. The Ramulator baseline uses separate memory-model
instances per active port, different address mapping, clock scaling and write
completion behavior. The 84-cycle baseline is therefore not yet comparable as an
equivalent memory system. No performance ratio or board timing claim is made.

## Reproduce the historical run

Use the [archived workflow](https://github.com/BENfrost-20/ramulator-examples/tree/6659629ae891e955d93833ca87013bf0cc2b63d9/fpga/hbm_reference#existing-validated-workspace) and its documented
prerequisites. The original run reused Bambu-generated RTL, Vivado projects, vendor
simulation exports and precompiled libraries from the Ferrandi workspace. The XCI
and case metadata record the configuration and the exact input hashes.
