#!/usr/bin/env python3
"""Validate the captured HACC cases and emit their aggregate TSV."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
from statistics import median
import subprocess
import sys

MODES = ("repeat", "chase", "stride", "word-write", "byte-write", "mixed", "read4")
SIZES = (4096, 65536, 262144)
STRIDES = (0, 1, 31, 1024)
ROOT = Path(__file__).resolve().parent


def launch_matrix(sweep):
    cases = [(mode, 4096, 257, 1) for mode in MODES]
    if sweep:
        cases.extend(
            (mode, words, 16384, stride)
            for words in SIZES
            for stride in STRIDES
            for mode in MODES
            if stride == 0 or mode not in ("repeat", "chase")
        )
    return [(*case, rep) for case in cases for rep in range(3 if sweep else 1)]


def capture(name, oracle):
    with (ROOT / "raw" / f"{name}.csv").open(newline="") as source:
        rows = list(csv.DictReader(source))
    log = (ROOT / "raw" / f"{name}.log").read_text().splitlines()
    expected = launch_matrix(name == "sweep")
    if len(rows) != len(expected) or len(log) != len(expected):
        raise ValueError(f"{name}: incomplete CSV or log")
    for row, line, (mode, words, iterations, stride, rep) in zip(rows, log, expected):
        key = (row["mode"], *(int(row[k]) for k in
                             ("words", "operations", "stride_words", "repetition")))
        core, drain = (int(row[k]) for k in ("core_cycles", "drain_cycles"))
        reads_per_iteration = 4 if mode == "read4" else int(mode not in ("word-write", "byte-write"))
        writes_per_iteration = int(mode in ("word-write", "byte-write", "mixed"))
        reads, writes = (int(row[k]) for k in ("logical_reads", "logical_writes"))
        if (key != (mode, words, iterations, stride, rep) or row["status"] != "pass"
                or int(row["seed"]) != 12345 + rep or row["hbm_bank"] != "0"
                or int(row["buffer_address"]) != 256
                or not 0 <= int(row["checksum"]) < 2**32 or not 0 < core <= drain
                or (reads, writes) != (reads_per_iteration * iterations, writes_per_iteration * iterations)):
            raise ValueError(f"{name}: invalid case {row}")
        if line != f"PASS {mode} words={words} stride={stride} rep={rep} core={core} drain={drain}":
            raise ValueError(f"{name}: log disagrees with CSV for {key}")
        if oracle:
            command = [str(oracle), mode, *(str(row[k]) for k in
                       ("words", "operations", "stride_words", "seed"))]
            native = subprocess.check_output(command, text=True).splitlines()
            if int(native[-1].split(",")[-1], 16) != int(row["checksum"]):
                raise ValueError(f"{name}: native checksum disagrees for {key}")
        yield key[:-1], core, drain, reads + writes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle", type=Path, help="Native test executable from the patched source")
    args = parser.parse_args()
    oracle = args.oracle.resolve() if args.oracle else None
    output = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    output.writerow(("capture", "mode", "words", "iterations", "stride_words", "repetitions",
                     "logical_accesses_per_launch", "core_cycles_min", "core_cycles_median",
                     "core_cycles_max", "cycles_per_logical_access_median",
                     "drain_gap_cycles_min", "drain_gap_cycles_max"))
    for name in ("smoke", "sweep"):
        groups = defaultdict(list)
        for case, core, drain, accesses in capture(name, oracle):
            groups[case].append((core, drain - core, accesses))
        for case, values in groups.items():
            cores, gaps, counts = zip(*values)
            output.writerow((name, *case, len(values), counts[0], min(cores), median(cores),
                             max(cores), f"{median(cores) / counts[0]:.6f}", min(gaps), max(gaps)))


if __name__ == "__main__":
    main()
