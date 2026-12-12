# Directional AXI latency

The marker launches at A and its first synchronizer observation at C align the native counters. The calculation pairs markers by level and temporal order, checks the 255-cycle A period, and requires anchors bracketing the transactions. All 14 HBM captures pass these checks. The C-invalid DDR captures cannot support this alignment.

The observation delay model uses the routed marker datapath interval, up to one C clock period of phase wait, and the reported clock uncertainty on either side. U55C datapath is 1.228–1.807 ns and U280 is 1.749–2.643 ns. Both use 0.281 ns clock uncertainty. The resulting intervals are conditional on this marker model and nominal 100/450 MHz clocks. They do not bound an additional synchronizer metastability cycle or unmodeled clock drift. The available timing reports provide routed estimates.

For each marker with A launch index a and C first-sync index c, the clock offset lies in a*10 - c*(20/9) plus the observation delay interval. Intersect these intervals across the capture. Apply the resulting offset to the native transaction timestamps. Forward and return share the same unknown offset, so their uncertainties are correlated and cancel in the sum.

## Measured intervals across the seven tests

These ranges include both variation between transactions and each alignment interval.

| Target | Forward AR | Return R | Forward AW | Forward W | Return B |
| --- | ---: | ---: | ---: | ---: | ---: |
| U55C HBM | 43.17–46.53 ns | 73.47–81.28 ns | 43.17–46.53 ns | 63.17–66.53 ns | 54.58–57.94 ns |
| U280 HBM | 42.58–47.37 ns | 73.74–85.20 ns | 42.58–47.37 ns | 62.58–67.37 ns | 53.74–58.53 ns |

Forward AR measures A_AR to C_AR. Return R measures C_R to A_R. Forward AW and W measure the respective A-to-C handshakes. Return B measures C_B to A_B. All measured transactions are serial single beat accesses.

## Repeat control

| Target | Read | Forward AR | Controller AR-to-R | Return R | Total at A |
| --- | --- | ---: | ---: | ---: | ---: |
| U55C HBM | first | 43.17–45.42 ns | 135.56 ns | 79.02–81.28 ns | 260 ns |
| U55C HBM | 2–4 | 43.17–45.42 ns | 120 ns | 74.58–76.83 ns | 240 ns |
| U280 HBM | first | 43.69–46.26 ns | 135.56 ns | 78.19–80.75 ns | 260 ns |
| U280 HBM | 2–4 | 43.69–46.26 ns | 120 ns | 73.74–76.31 ns | 240 ns |

A representative steady read is about 45 ns forward, 120 ns between the controller handshakes, and 75 ns return. The forward/return proportions of the 120 ns transport sum are about 37.5% and 62.5%.

HBM writes have a separate path. W reaches C about 65 ns after acceptance at A, followed by 28.89 ns W-to-B at C and about 56 ns B return. The W-to-B total at A is 150 ns. AW reaches C about 45 ns after A, with W accepted 30 ns later at A and roughly 49–51 ns later at C. Thus AW-to-B at A is 180 ns.

## Relationship to the simulator

The delivered HBM bridge assumes 40/80 ns read transport. The new marker calculation centers closer to 45/75 ns. Its 116 ns write transport is split 58/58 ns before controller-edge and A-edge quantization. Compare these configured delays with the effective handshake intervals in the simulator trace before tuning the model, since the bridge quantizes both legs.

The DDR bridge assumes equal forward/return legs of 101.75/101.75 ns for reads and 106.5/106.5 ns for writes. Current DDR captures validate total latency at A only. Their C invalid flag prevents an independent measurement of those legs.

Run the calculation from the repo root with:

```bash
python3 -B validation/hacc-100939/directions.py
```

The [per-transaction intervals](evidence/directional-latencies.tsv) and [marker bounds and pairings](evidence/directional-markers.json) preserve the calculation.
