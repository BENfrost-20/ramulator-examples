# Calibrated Ramulator and AXI parameters

These profiles describe the 100 MHz kernel and memory paths in the three
validated HACC deployments. The manifests record the platform hashes, image
UUIDs, RTL hashes and bank bindings. A change to the shell, bank, clock,
controller or kernel configuration calls for renewed validation.

| Target | Memory path | Controller clock | Ramulator 2.1 | Deployment manifest |
| --- | --- | ---: | --- | --- |
| U280 HBM | `m_axi_0` → `HBM[0]` | 450 MHz | [HBM2 open-page](u280_hbm.yaml) | [U280 HBM](../../../fpga/calibration/results/ila-ac-20261130/sources/u280-hbm-ila/deployment/manifest.json) |
| U280 DDR4 | `m_axi_0` → `DDR[0]` | approximately 300 MHz | [DDR4 ClosedCAP](u280_ddr4.yaml) | [U280 DDR4](../../../fpga/calibration/results/ila-ac-20261130/sources/u280-ddr-ila/deployment/manifest.json) |
| U55C HBM | `m_axi_0` → `HBM[0]` | 450 MHz | [HBM2 open-page](u55c_hbm.yaml) | [U55C HBM](../../../fpga/calibration/results/ila-ac-20261130/sources/u55c-hbm-ila/deployment/manifest.json) |

The [AXI bridge JSON](../bridge.json) configures transport, controller
pipeline residue, write response and clocking. The
[validation report](../VALIDATION_REPORT.md#calibrated-parameters) explains
the units, fit inputs, baseline YAML and 50/50 transport split assumption.
