#!/usr/bin/env python3
"""Compare matched hardware sweeps across boards or between base and ILA images."""
import argparse
from collections import defaultdict
import csv
from fractions import Fraction
import json
from pathlib import Path
from statistics import median
import sys

KEYS = ("mode", "words", "operations", "stride_words", "seed", "repetition")
REFERENCE = Path(__file__).resolve().parent / "u55c-hbm2-suite-20261129" / "raw"


def read_capture(directory):
    manifest = json.loads((directory / "manifest.json").read_text())
    if (manifest.get("target"), manifest.get("case"), manifest.get("kernel_clock_mhz")) != (
            "hw", "memory_benchmark", 100):
        raise ValueError(f"{directory}: expected a 100 MHz hardware memory_benchmark")
    if not isinstance(manifest.get("board"), str) or not manifest["board"]:
        raise ValueError(f"{directory}: missing board")
    memory = manifest.get("memory")
    if not isinstance(memory, dict) or set(memory) != {"m_axi_0"} or not memory["m_axi_0"]:
        raise ValueError(f"{directory}: expected one mapped memory resource")
    sources = manifest["rtl_source_sha256"]
    if len(sources) != 2 or not all(
        name in sources for name in ("fpga/calibration/benchmark/memory_benchmark.c",
                                     "fpga/calibration/benchmark/memory_benchmark.h")
    ):
        raise ValueError(f"{directory}: missing C benchmark fingerprints")

    rows = {}
    with (directory / "sweep.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            key = (row["mode"], *(int(row[name]) for name in KEYS[1:]))
            core, drain, reads, writes, checksum = (
                int(row[name]) for name in ("core_cycles", "drain_cycles",
                                           "logical_reads", "logical_writes", "checksum")
            )
            if (key in rows or row["status"] != "pass" or not 0 < core <= drain
                    or min(reads, writes) < 0 or not reads + writes or not 0 <= checksum < 2**32):
                raise ValueError(f"{directory}: invalid, failed or duplicate case {key}")
            rows[key] = (core, drain, reads, writes, checksum)
    if not rows:
        raise ValueError(f"{directory}: empty sweep")
    return manifest, rows


def compare(reference, candidate):
    ref_manifest, hbm = read_capture(reference)
    ddr_manifest, ddr = read_capture(candidate)
    for manifest, rows, board, bank in ((ref_manifest, hbm, "xcu55c", "HBM[0]"),
                                        (ddr_manifest, ddr, "xcu280", "DDR[0]")):
        if (manifest["board"], manifest["memory"], len(rows)) != (board, {"m_axi_0": bank}, 219):
            raise ValueError(f"Expected the complete 219-launch {board} {bank} sweep")
    if ref_manifest["rtl_source_sha256"] != ddr_manifest["rtl_source_sha256"]:
        raise ValueError("The hardware images used different benchmark C sources")
    if hbm.keys() != ddr.keys():
        missing = sorted(hbm.keys() - ddr.keys())
        extra = sorted(ddr.keys() - hbm.keys())
        raise ValueError(f"Sweep keys differ; missing {missing[:3]}, extra {extra[:3]}")

    groups = defaultdict(list)
    for key, (hbm_core, hbm_drain, reads, writes, checksum) in hbm.items():
        ddr_core, ddr_drain, ddr_reads, ddr_writes, ddr_checksum = ddr[key]
        if (reads, writes, checksum) != (ddr_reads, ddr_writes, ddr_checksum):
            raise ValueError(f"Logical traffic or checksum differs for {key}")
        groups[key[:4]].append((key[4], key[5], reads + writes, hbm_core,
                                ddr_core, hbm_drain - hbm_core, ddr_drain - ddr_core))

    if len(groups) != 73:
        raise ValueError("Expected 73 matched sweep configurations")
    for key, values in groups.items():
        seeds, repetitions, counts, hbm_core, ddr_core, hbm_gap, ddr_gap = zip(*values)
        if set(zip(seeds, repetitions)) != {(12345 + rep, rep) for rep in range(3)} or len(set(counts)) != 1:
            raise ValueError(f"Expected three matched repetitions for {key}")
        # Compare corresponding seeds first, then take the median of the ratios.
        ratios = [Fraction(ddr, hbm) for hbm, ddr in zip(hbm_core, ddr_core)]
        def decimal(value):
            return f"{float(value):.6f}"
        yield (*key, counts[0], decimal(Fraction(median(hbm_core), counts[0])),
               decimal(Fraction(median(ddr_core), counts[0])),
               *(decimal(value) for value in (min(ratios), median(ratios), max(ratios))),
               min(hbm_gap), max(hbm_gap), min(ddr_gap), max(ddr_gap))


def compare_base_ila(base, ila):
    base_manifest, base_rows = read_capture(base)
    ila_manifest, ila_rows = read_capture(ila)
    if base_manifest.get("ila_files_sha256") or not ila_manifest.get("ila_files_sha256"):
        raise ValueError("Expected a base manifest followed by an instrumented ILA manifest")
    for field in ("board", "memory", "rtl_source_sha256"):
        if base_manifest[field] != ila_manifest[field]:
            raise ValueError(f"Base and ILA manifests disagree on {field}")
    grouped = []
    for rows in (base_rows, ila_rows):
        by_case = defaultdict(lambda: defaultdict(list))
        for key in sorted(rows):
            by_case[key[:4]][key[4]].append(rows[key])
        grouped.append(by_case)
    base_cases, ila_cases = grouped
    if base_cases.keys() != ila_cases.keys():
        raise ValueError("Base and ILA scenario matrices differ")
    for case, before in sorted(base_cases.items()):
        after = ila_cases[case]
        pairs = [(left, right) for seed in sorted(before.keys() & after.keys())
                 for left, right in zip(before[seed], after[seed])]
        if not pairs:
            raise ValueError(f"No shared seeds for {case}")
        for left, right in pairs:
            if left[2:] != right[2:]:
                raise ValueError(f"Logical traffic or checksum differs for {case}")
        unmatched = [sum(map(len, vectors.values())) - len(pairs) for vectors in (before, after)]
        for index, counter in enumerate(("core_cycles", "drain_cycles")):
            baseline = [left[index] for left, _ in pairs]
            instrumented = [right[index] for _, right in pairs]
            delta = [right - left for left, right in zip(baseline, instrumented)]
            percent = [Fraction(100 * diff, value) for diff, value in zip(delta, baseline)]
            yield (*case, counter, len(pairs), *unmatched,
                   *(float(value) for data in (baseline, instrumented, delta, percent)
                     for value in (min(data), median(data), max(data))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("u280_run", nargs="?", type=Path, help="U280 DDR4 capture for cross-board mode")
    parser.add_argument("--u55c-run", type=Path, help="U55C HBM reference capture")
    parser.add_argument("--base-run", type=Path, help="Base capture for same-board comparison")
    parser.add_argument("--ila-run", type=Path, help="ILA capture for same-board comparison")
    args = parser.parse_args()
    same_board = args.base_run is not None or args.ila_run is not None
    if same_board:
        if not args.base_run or not args.ila_run or args.u280_run or args.u55c_run:
            parser.error("--base-run and --ila-run must be used together, without cross-board arguments")
    elif not args.u280_run:
        parser.error("provide u280_run for a cross-board comparison, or --base-run and --ila-run")
    try:
        rows = (list(compare_base_ila(args.base_run, args.ila_run)) if same_board
                else list(compare(args.u55c_run or REFERENCE, args.u280_run)))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"ERROR: {error}\n")
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    if same_board:
        writer.writerow(("mode", "words", "iterations", "stride_words", "counter", "paired",
                         "unmatched_base", "unmatched_ila",
                         *(f"{column}_{stat}" for column in ("base", "ila", "delta_cycles", "delta_pct")
                           for stat in ("min", "median", "max"))))
    else:
        writer.writerow(("mode", "words", "iterations", "stride_words", "logical_accesses_per_launch",
                         "u55c_cycles_per_access", "u280_cycles_per_access",
                         "u280_over_u55c_min", "u280_over_u55c_median", "u280_over_u55c_max",
                         "u55c_drain_gap_min", "u55c_drain_gap_max", "u280_drain_gap_min", "u280_drain_gap_max"))
    writer.writerows(rows)


if __name__ == "__main__":
    main()
