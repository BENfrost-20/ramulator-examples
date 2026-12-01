# HACC A/C ILA campaign, 30 November 2026

All 21 captures passed the benchmark host and the A/C integrity checks. Each tap returned 1,024 hardware samples with the trigger at position 16. Both ports completed the expected transactions with zero AXI errors. Tap C reported no CDC loss. The validated xclbin UUID was checked on the device for every launch. No FPGA build or sweep was run.

| Image | Node | User BDF | Loaded xclbin UUID | Captures |
|---|---|---|---|---:|
| u280-hbm-ila | hacc-legacy-01 | 0000:af:00.1 | 2eb99969-7e4b-f115-6ca3-e7539a808f07 | 8 |
| u280-ddr-ila | hacc-legacy-01 | 0000:af:00.1 | 65336b72-27e4-124a-a002-ddced5b974c2 | 8 |
| u55c-hbm-ila | hacc-u55c-01 | 0000:c4:00.1 | e92b753a-01de-6049-d3a6-b06be5a4e429 | 5 |

The operator identified both bookings as the same ones used for the preceding sweeps. Those sweep receipts record the numeric ID as unspecified. The booking IDs for this campaign are therefore unverified. The U250 image was outside the acquired campaign.

The two U280 images share all five prepared RTL hashes, including the instrumented Tap A wrapper. Their archived XO hashes differ. The host checks 256 guard bytes at each end of the board buffer.

## Paired latency

All entries are medians. Parentheses contain cycles at the indicated tap. The round-trip parentheses show equivalent A and C cycles, respectively. Isolated latency starts at AR acceptance or the later of AW and W acceptance and ends at the first response VALID. Read4 uses per-tap AR-to-first-R handshakes. A common directional timebase was unavailable. A dagger marks observed write intervals with backpressure, which the nominal transport estimator excludes.

| Image | Case | Transaction | L_A ns (A cycles) | L_C ns (C cycles) | A−C ns (A cycles / C cycles) | Read / write count per tap | Lost |
|---|---|---|---:|---:|---:|---:|---:|
| u280-hbm-ila | chase | read | 260.00 (26) | 135.56 (61) | 124.44 (12.44 / 56.00) | 4 / 0 | 0 |
| u280-hbm-ila | repeat | read | 240.00 (24) | 120.00 (54) | 120.00 (12.00 / 54.00) | 4 / 0 | 0 |
| u280-hbm-ila | stride-wide | read | 280.00 (28) | 151.11 (68) | 128.89 (12.89 / 58.00) | 4 / 0 | 0 |
| u280-hbm-ila | word-write | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11 / 54.50) † | 0 / 4 | 0 |
| u280-hbm-ila | byte-write | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11 / 54.50) † | 0 / 4 | 0 |
| u280-hbm-ila | mixed | read | 280.00 (28) | 151.11 (68) | 128.89 (12.89 / 58.00) | 4 / 4 | 0 |
| u280-hbm-ila | mixed | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11 / 54.50) † | 4 / 4 | 0 |
| u280-hbm-ila | read4-standard | read | 280.00 (28) | 151.11 (68) | — | 8 / 0 | 0 |
| u280-hbm-ila | read4-stride0 | read | 280.00 (28) | 151.11 (68) | — | 8 / 0 | 0 |
| u280-ddr-ila | chase | read | 300.00 (30) | 89.96 (27) | 210.04 (21.00 / 63.04) | 4 / 0 | 0 |
| u280-ddr-ila | repeat | read | 300.00 (30) | 89.96 (27) | 210.04 (21.00 / 63.04) | 4 / 0 | 0 |
| u280-ddr-ila | stride-wide | read | 300.00 (30) | 89.96 (27) | 210.04 (21.00 / 63.04) | 4 / 0 | 0 |
| u280-ddr-ila | word-write | write | 220.00 (22) | 3.33 (1) | 216.67 (21.67 / 65.03) | 0 / 4 | 0 |
| u280-ddr-ila | byte-write | write | 220.00 (22) | 3.33 (1) | 216.67 (21.67 / 65.03) | 0 / 4 | 0 |
| u280-ddr-ila | mixed | read | 300.00 (30) | 89.96 (27) | 210.04 (21.00 / 63.04) | 4 / 4 | 0 |
| u280-ddr-ila | mixed | write | 220.00 (22) | 3.33 (1) | 216.67 (21.67 / 65.03) | 4 / 4 | 0 |
| u280-ddr-ila | read4-standard | read | 300.00 (30) | 89.96 (27) | — | 8 / 0 | 0 |
| u280-ddr-ila | read4-stride0 | read | 300.00 (30) | 89.96 (27) | — | 8 / 0 | 0 |
| u55c-hbm-ila | chase | read | 260.00 (26) | 135.56 (61) | 124.44 (12.44 / 56.00) | 4 / 0 | 0 |
| u55c-hbm-ila | repeat | read | 240.00 (24) | 120.00 (54) | 120.00 (12.00 / 54.00) | 4 / 0 | 0 |
| u55c-hbm-ila | word-write | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11 / 54.50) † | 0 / 4 | 0 |
| u55c-hbm-ila | read4-standard | read | 280.00 (28) | 151.11 (68) | — | 8 / 0 | 0 |
| u55c-hbm-ila | read4-stride0 | read | 280.00 (28) | 151.11 (68) | — | 8 / 0 | 0 |

## U280 controller and interconnection

For chase, repeat, wide stride and mixed reads, DDR4 raised L_A by 20 to 60 ns. L_C decreased by 30.04 to 61.15 ns and the A−C difference increased by 81.15 to 90.04 ns. For chase the decomposition is +40.00 ns = −45.59 ns at C +85.59 ns in A−C. The isolated tests identify the direction of the effect. A share of the 16.67% long-sweep change cannot be estimated from these short launches.

Both word and byte writes showed A/C medians of 150.00/28.89 ns on HBM and 220.00/3.33 ns on DDR4. Tap A on HBM stalled W for three cycles per write. For both write sizes the descriptive change is +70.00 ns = −25.56 ns at C +95.56 ns in A−C. The write masks account for four enabled bytes per word write and one per byte write on both taps, without a latency difference between sizes. BVALID at C is an AXI response boundary. A one-cycle DDR4 B response cannot identify media completion or the internal ECC read-modify-write cost.

## Read4 and calibration

Both read4 variants had one request in flight at each tap on all images and zero observed backpressure. U280 HBM and U55C HBM had identical median AR spacing of 300 ns at both taps and median first-response latency of 280.00 ns at A and 151.11 ns at C. U280 HBM had worse maxima at C than U55C, 187 versus 68 native cycles for stride one and 147 versus 68 for stride zero. The U280 HBM hosts took 271 and 263 core cycles, compared with 246 and 245 on U55C. These short samples show the opposite ordering of the 4.76% advantage observed in the long base sweeps. They rule out overlap as an explanation in the captured windows. The long-run mechanism remains unqualified.

Use the qualified isolated read intervals as initial Ramulator calibration targets for these addresses and conditions. The next targeted measurements are repeated read4 launches at bounded lengths with controlled address mapping and phase, plus a same-line write followed by dependent read-back contrasted with a full native-beat write. This would test write visibility and the cost of partial writes beyond the initial AXI response.

## Reproduction

Run the pinned local analyzer from this directory using the archived validation modules.

```bash
python3 -B analyze.py "$PWD" --repo "$PWD/provenance"
```

The host and Vivado 2022.2 Hardware Manager ran over authenticated SSH sessions. The public XVC devices were served by loopback-only bridges on the experiment nodes. The acquisition Tcl keeps the bundle capture flow and checks the current ILA control settings before writing them. Where Vivado emitted the extended Radix label, only the decoder input copy was normalized. Raw Vivado exports remain in each case raw directory. The pilot directories preserve the earlier setup failures.
