#!/usr/bin/env python3
"""Validate captured DDR4 reads and compare nearest-rank quantiles."""
import csv
from math import ceil
from pathlib import Path
from statistics import mean
import sys

ROOT = Path(__file__).resolve().parent


def read(path):
    with path.open(newline="") as source:
        rows = list(csv.DictReader(source))
    if len(rows) != 1000:
        raise ValueError(f"{path}: expected 1,000 reads")
    latencies = []
    previous = 0
    for number, row in enumerate(rows, 1):
        sample, ar, rv, r, delay = (int(row[k]) for k in
                                   ("sample", "ar_cycle", "rvalid_cycle", "r_cycle", "latency_cycles"))
        if sample != number or ar < previous + 50 or not ar < rv == r or delay != r - ar:
            raise ValueError(f"{path}: invalid timing at sample {number}")
        previous = r
        latencies.append(delay)
    return latencies


def summary(name, values):
    ordered = sorted(values)
    quantiles = [ordered[ceil(len(values) * p) - 1] for p in (0.50, 0.95, 0.99)]
    return name, len(values), *quantiles, max(values), f"{mean(values):.6f}"


def main():
    historical = ROOT.parents[2] / "hbm_reference" / "evidence"
    groups = {
        "2026-11-24": sorted(historical.glob("spaced_reads_u280_ddr_legacy01_run*_20261124.csv")),
        "2026-11-29": sorted((ROOT / "raw").glob("ddr-baseline-*.csv")),
    }
    output = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    output.writerow(("capture", "samples", "p50_cycles", "p95_cycles", "p99_cycles",
                     "max_cycles", "mean_cycles"))
    for date, paths in groups.items():
        if len(paths) != 3 or len({p.read_bytes() for p in paths}) != 3:
            raise ValueError(f"{date}: expected three distinct capture files")
        pooled = []
        for rep, path in enumerate(paths, 1):
            values = read(path)
            output.writerow(summary(f"{date} run {rep}", values))
            pooled.extend(values)
        output.writerow(summary(f"{date} pooled", pooled))


if __name__ == "__main__":
    main()
