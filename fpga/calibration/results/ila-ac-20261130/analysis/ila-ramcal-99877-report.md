# HACC A/C ILA captures, reservation 99877

27 validated captures. Reservation window was 11:54 to 14:54 CET on 30 November 2026.
Each accepted capture has matching completion counts at both taps, a passing functional host, no AXI response errors, 1,024 entries, the trigger at position 16, and zero reported CDC loss.

| Target | Node | BDF | Runtime xclbin UUID | Valid captures |
|---|---|---|---|---:|
| u280-ddr-ila | hacc-legacy-01 | 0000:af:00.1 | 65336b72-27e4-124a-a002-ddced5b974c2 | 9 |
| u280-hbm-ila | hacc-legacy-01 | 0000:af:00.1 | 2eb99969-7e4b-f115-6ca3-e7539a808f07 | 9 |
| u55c-hbm-ila | hacc-u55c-01 | 0000:c4:00.1 | e92b753a-01de-6049-d3a6-b06be5a4e429 | 9 |

The two U280 bundles have identical prepared RTL fingerprints and distinct XO hashes. The hardware ABI checks 256 guard bytes per side. The separate C oracle uses 64-byte guard regions.
Vivado 2022.2 Hardware Manager uses the original logic of the bundled acquisition Tcl with idempotent control setup. The raw CSVs are preserved. The decoder-input copies normalize the Vivado Radix header.

## Observed medians

Parentheses hold native cycles for each tap. The A−C column gives equivalent cycles at A and C. For isolated requests the endpoint is first response VALID. Read4 reports AR-to-first-R handshakes separately at each tap. The A−C column is intentionally empty for read4.

| Target | Case | Kind | L_A ns (cycles) | L_C ns (cycles) | A−C ns (A/C cycles) | Reads/Writes per tap | Lost | Qualification |
|---|---|---|---:|---:|---:|---:|---:|---|
| u280-hbm-ila | chase | read | 260.00 (26) | 135.56 (61) | 124.44 (12.44/56.00) | 4/0 | 0 | 0 excluded |
| u280-hbm-ila | repeat | read | 240.00 (24) | 120.00 (54) | 120.00 (12.00/54.00) | 4/0 | 0 | 0 excluded |
| u280-hbm-ila | stride-small | read | 240.00 (24) | 120.00 (54) | 120.00 (12.00/54.00) | 4/0 | 0 | 0 excluded |
| u280-hbm-ila | stride-wide | read | 280.00 (28) | 151.11 (68) | 128.89 (12.89/58.00) | 4/0 | 0 | 0 excluded |
| u280-hbm-ila | word-write | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11/54.50) | 0/4 | 0 | 4 excluded; observed intervals only, backpressure present |
| u280-hbm-ila | byte-write | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11/54.50) | 0/4 | 0 | 4 excluded; observed intervals only, backpressure present |
| u280-hbm-ila | mixed | read | 280.00 (28) | 151.11 (68) | 128.89 (12.89/58.00) | 4/4 | 0 | 0 excluded |
| u280-hbm-ila | mixed | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11/54.50) | 4/4 | 0 | 4 excluded; observed intervals only, backpressure present |
| u280-hbm-ila | read4-standard | — | 280.00 (28) | 151.11 (68) | — | 8/0 | 0 | read4: per-tap metrics |
| u280-hbm-ila | read4-stride0 | — | 280.00 (28) | 151.11 (68) | — | 8/0 | 0 | read4: per-tap metrics |
| u280-ddr-ila | chase | read | 300.00 (30) | 89.96 (27) | 210.04 (21.00/63.04) | 4/0 | 0 | 0 excluded |
| u280-ddr-ila | repeat | read | 300.00 (30) | 89.96 (27) | 210.04 (21.00/63.04) | 4/0 | 0 | 0 excluded |
| u280-ddr-ila | stride-small | read | 300.00 (30) | 89.96 (27) | 210.04 (21.00/63.04) | 4/0 | 0 | 0 excluded |
| u280-ddr-ila | stride-wide | read | 300.00 (30) | 89.96 (27) | 210.04 (21.00/63.04) | 4/0 | 0 | 0 excluded |
| u280-ddr-ila | word-write | write | 220.00 (22) | 3.33 (1) | 216.67 (21.67/65.03) | 0/4 | 0 | 0 excluded |
| u280-ddr-ila | byte-write | write | 220.00 (22) | 3.33 (1) | 216.67 (21.67/65.03) | 0/4 | 0 | 0 excluded |
| u280-ddr-ila | mixed | read | 300.00 (30) | 89.96 (27) | 210.04 (21.00/63.04) | 4/4 | 0 | 0 excluded |
| u280-ddr-ila | mixed | write | 220.00 (22) | 3.33 (1) | 216.67 (21.67/65.03) | 4/4 | 0 | 0 excluded |
| u280-ddr-ila | read4-standard | — | 300.00 (30) | 89.96 (27) | — | 8/0 | 0 | read4: per-tap metrics |
| u280-ddr-ila | read4-stride0 | — | 300.00 (30) | 89.96 (27) | — | 8/0 | 0 | read4: per-tap metrics |
| u55c-hbm-ila | chase | read | 260.00 (26) | 135.56 (61) | 124.44 (12.44/56.00) | 4/0 | 0 | 0 excluded |
| u55c-hbm-ila | repeat | read | 240.00 (24) | 120.00 (54) | 120.00 (12.00/54.00) | 4/0 | 0 | 0 excluded |
| u55c-hbm-ila | word-write | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11/54.50) | 0/4 | 0 | 4 excluded; observed intervals only, backpressure present |
| u55c-hbm-ila | read4-standard | — | 280.00 (28) | 151.11 (68) | — | 8/0 | 0 | read4: per-tap metrics |
| u55c-hbm-ila | read4-stride0 | — | 280.00 (28) | 151.11 (68) | — | 8/0 | 0 | read4: per-tap metrics |
| u55c-hbm-ila | stride-small | read | 240.00 (24) | 120.00 (54) | 120.00 (12.00/54.00) | 4/0 | 0 | 0 excluded |
| u55c-hbm-ila | stride-wide | read | 280.00 (28) | 151.11 (68) | 128.89 (12.89/58.00) | 4/0 | 0 | 0 excluded |
| u55c-hbm-ila | byte-write | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11/54.50) | 0/4 | 0 | 4 excluded; observed intervals only, backpressure present |
| u55c-hbm-ila | mixed | read | 275.00 (27.5) | 151.11 (68) | 125.00 (12.50/56.25) | 4/4 | 0 | 0 excluded |
| u55c-hbm-ila | mixed | write | 150.00 (15) | 28.89 (13) | 121.11 (12.11/54.50) | 4/4 | 0 | 4 excluded; observed intervals only, backpressure present |

## U280 DDR4 minus HBM

The change in L_A is decomposed as the change in L_C plus the change in the A−C interval. These are matched short launches. The +16.67% total and +25.8% write sweep changes are long-launch metrics and lack a transaction-level attribution from these traces.

| Case | Kind | Basis | Δ L_A (ns) | Δ L_C (ns) | Δ (A−C) (ns) |
|---|---|---|---:|---:|---:|
| chase | read | qualified | +40.00 | -45.59 | +85.59 |
| repeat | read | qualified | +60.00 | -30.04 | +90.04 |
| stride-small | read | qualified | +60.00 | -30.04 | +90.04 |
| stride-wide | read | qualified | +20.00 | -61.15 | +81.15 |
| word-write | write | observed_with_backpressure | +70.00 | -25.56 | +95.56 |
| byte-write | write | observed_with_backpressure | +70.00 | -25.56 | +95.56 |
| mixed | read | qualified | +20.00 | -61.15 | +81.15 |
| mixed | write | observed_with_backpressure | +70.00 | -25.56 | +95.56 |

## Address-stride tests

The addresses below are observed at the controller-facing AXI interface before any DRAM channel, bank, or row decoding. The stride cases use identical seed and buffer length. A wide AXI stride is a locality probe. Actual row-buffer state and hit/miss classification require the controller mapping and command evidence.

| Target | Case | L_C samples (cycles) | L_C median (ns) | Controller AXI read addresses |
|---|---|---|---:|---|
| u280-ddr-ila | repeat | 27, 27, 27, 27 | 89.96 | 0xc1e4, 0xc1e4, 0xc1e4, 0xc1e4 |
| u280-ddr-ila | stride-small | 58, 27, 27, 27 | 89.96 | 0xc1e4, 0xc1e8, 0xc1ec, 0xc1f0 |
| u280-ddr-ila | stride-wide | 27, 27, 27, 27 | 89.96 | 0xc1e4, 0x1c1e4, 0x2c1e4, 0x3c1e4 |
| u280-hbm-ila | repeat | 61, 54, 54, 54 | 120.00 | 0xc1e4, 0xc1e4, 0xc1e4, 0xc1e4 |
| u280-hbm-ila | stride-small | 61, 54, 54, 54 | 120.00 | 0xc1e4, 0xc1e8, 0xc1ec, 0xc1f0 |
| u280-hbm-ila | stride-wide | 61, 68, 68, 68 | 151.11 | 0xc1e4, 0x1c1e4, 0x2c1e4, 0x3c1e4 |
| u55c-hbm-ila | repeat | 61, 54, 54, 54 | 120.00 | 0xc1e4, 0xc1e4, 0xc1e4, 0xc1e4 |
| u55c-hbm-ila | stride-small | 61, 54, 54, 54 | 120.00 | 0xc1e4, 0xc1e8, 0xc1ec, 0xc1f0 |
| u55c-hbm-ila | stride-wide | 61, 68, 68, 68 | 151.11 | 0xc1e4, 0x1c1e4, 0x2c1e4, 0x3c1e4 |

## Read4

| Target | Case | Tap | Peak in flight | Median AR gap (ns) | Median first R (ns) | Max first R (cycles) | Stall cycles |
|---|---|---|---:|---:|---:|---:|---|
| u280-hbm-ila | read4-standard | a | 1 | 300.00 | 280.00 | 49 | {} |
| u280-hbm-ila | read4-standard | c | 1 | 300.00 | 151.11 | 162 | {} |
| u280-hbm-ila | read4-stride0 | a | 1 | 300.00 | 280.00 | 47 | {} |
| u280-hbm-ila | read4-stride0 | c | 1 | 300.00 | 151.11 | 153 | {} |
| u280-ddr-ila | read4-standard | a | 1 | 320.00 | 300.00 | 30 | {} |
| u280-ddr-ila | read4-standard | c | 1 | 319.87 | 89.96 | 27 | {} |
| u280-ddr-ila | read4-stride0 | a | 1 | 320.00 | 300.00 | 59 | {} |
| u280-ddr-ila | read4-stride0 | c | 1 | 319.87 | 89.96 | 116 | {} |
| u55c-hbm-ila | read4-standard | a | 1 | 300.00 | 280.00 | 38 | {} |
| u55c-hbm-ila | read4-standard | c | 1 | 300.00 | 151.11 | 116 | {} |
| u55c-hbm-ila | read4-stride0 | a | 1 | 300.00 | 280.00 | 42 | {} |
| u55c-hbm-ila | read4-stride0 | c | 1 | 300.00 | 151.11 | 132 | {} |

## Scope

No common directional timebase was qualified. AXI BVALID establishes the controller-facing response time. It does not certify media completion or reveal an internal ECC read-modify-write. Raw and decoded probes remain in the individual case directories. See the write table for exact WSTRB masks and the per-case JSON for excluded samples and local timings.

Run the archived analysis using:

```bash
python3 -B analyze.py "$PWD" --repo "$PWD/provenance"
python3 -B summarize.py "$PWD"
```
