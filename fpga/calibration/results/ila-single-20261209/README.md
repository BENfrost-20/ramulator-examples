# U55C single-ILA native timestamps

Booking 100798 on `hacc-u55c-03` ran four isolated reads on HBM[0] on
9 December 2026. Vivado and Vitis 2022.2 built the image. Vivado Hardware
Manager 2024.2 acquired the trace. The host passed with 139 core cycles and
140 drain cycles. The constrained clocks were 100 MHz at accelerator tap A
and nominally 450 MHz at controller tap C.

| Location | Contents |
| --- | --- |
| [hardware](hardware/) | Original HACC results archive, byte-exact ILA CSV and VCD, host counters, decoder JSON, aligned VCD and latency table |
| [deployment](deployment/) | Original build manifest, probe map and binding receipts, exported checksums, and routed timing/CDC reports |
| [simulation](simulation/) | Original Bambu simulation VCD and the first hardware/simulation overlay with its comparison CSV |
| [comparison-900mhz](comparison-900mhz/) | Hardware/simulation overlay, comparison CSV and 900 MHz HBM2 Ramulator 2.1 YAML |

The original HACC run identifier was `repeat-timestamps.4r1GEvwW`. Its
recorded build SHA-256 matches
`hacc-memory-benchmark-u55c-single-ila-timestamps.TqmQLkBP.tar.gz`.
The complete deployment bundle and its checksum are stored locally under
`.local/ila-single-20261209/` at the repository root. The extracted build
checksums describe the complete deployment bundle. Use this dataset's own
[SHA256SUMS](SHA256SUMS) to verify the archived files.

## Interpretation

- The raw VCD event indices match ILA buffer samples. Use the aligned VCD for
  the 10 ns sample spacing. Its `*_est` controller pulses are visualization
  annotations drawn at the estimated event position, and `*_edge_interval`
  encodes the modeled uncertainty range of the rising edge.
- The decoder reproduced the archived native read events and round-trip
  transport, 124.444 ns for the first two reads and 120 ns for the last two.
  The directional values in the derived latency table use the marker delay
  model. The routed marker datapath ranges from 1.298 to 1.875 ns, and the
  aligned view also accounts for up to one C clock period of phase wait.
- Matching the simulation's internal HBM2 clock to 900 MHz leaves the AXI C
  tap at 450 MHz. The read intervals match for reads 1, 3 and 4. For read 2,
  the hardware interval is 260 ns longer at A and about 255.556 ns longer
  at C. The four-read trace does not identify the cause of the residual.
