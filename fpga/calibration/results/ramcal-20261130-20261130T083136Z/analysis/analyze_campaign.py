from collections import defaultdict
import csv
import gzip
import importlib.util
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys


def write_tsv(path, headers, rows):
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)


def counts(path):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    return len(rows), sum(row["status"] == "pass" for row in rows)


def recorded(line_prefix, text):
    return next(line[len(line_prefix):].strip() for line in text.splitlines()
                if line.startswith(line_prefix))


def measure(snapshot, output):
    comparison = snapshot / "provenance" / "compare_sweeps.py"
    spec = importlib.util.spec_from_file_location("compare_sweeps", comparison)
    compare = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(compare)

    runs = snapshot / "runs"
    inventory = []
    all_rows = {}
    common_sources = None
    for run in sorted(runs.iterdir()):
        manifest, sweep = compare.read_capture(run)
        smoke_counts = counts(run / "smoke.csv")
        sweep_counts = counts(run / "sweep.csv")
        if smoke_counts != (7, 7) or sweep_counts != (219, 219):
            raise ValueError(f"Incomplete benchmark: {run}")
        if common_sources is None:
            common_sources = manifest["rtl_source_sha256"]
        if common_sources != manifest["rtl_source_sha256"]:
            raise ValueError(f"Unexpected workload source fingerprint: {run}")
        all_rows[run.name] = sweep
        node = (run / "node.txt").read_text()
        platform = (run / "platform-after.txt").read_text()
        memory = (run / "memory-after.txt").read_text().lower()
        uuid = manifest["xclbin"]["xclbin_uuid"]
        if f"xclbin uuid: {uuid.lower()}" not in memory or not re.search(
                r"DATA_CLK\s+\(Data\)\s*:\s*100 MHz\b", platform):
            raise ValueError(f"Runtime image or clock mismatch: {run}")
        traces = sum(folder.joinpath("raw/a.csv").is_file() and folder.joinpath("raw/c.csv").is_file()
                     for folder in run.glob("trace-*"))
        timing_path = run / "timing" / "implementation-timing.rpt"
        if timing_path.is_file():
            timing = timing_path.read_text()
        else:
            with gzip.open(timing_path.with_suffix(".rpt.gz"), "rt") as stream:
                timing = stream.read()
        summary = timing.split("Design Timing Summary", 1)[1]
        slack = re.search(r"(?m)^\s*(-?\d+\.\d+)\s+-?\d+\.\d+\s+\d+\s+\d+\s+(-?\d+\.\d+)", summary)
        if not slack:
            raise ValueError(f"Missing routed timing summary: {run}")
        inventory.append((run.name, node.splitlines()[0], node.splitlines()[1],
                          recorded("BDF:", node), recorded("Booking:", node), manifest["board"],
                          manifest["memory"]["m_axi_0"], 100, uuid, manifest["xo_sha256"],
                          *slack.groups(), smoke_counts[1], sweep_counts[1], traces))

    write_tsv(output / "run-inventory.tsv",
              ("target", "run_start_utc", "node", "bdf", "booking", "board", "memory",
               "data_clock_mhz", "xclbin_uuid", "xo_sha256", "wns_ns", "whs_ns",
               "smoke_pass", "sweep_pass", "complete_ac_captures"), inventory)

    hardware_pairs = [("u280-hbm-base", "u280-ddr-base"),
                      ("u280-hbm-ila", "u280-ddr-ila"),
                      ("u55c-hbm-base", "u280-hbm-base"),
                      ("u55c-hbm-ila", "u280-hbm-ila")]
    platforms = ("u280-hbm", "u280-ddr", "u55c-hbm")
    ila_pairs = [(f"{platform}-base", f"{platform}-ila") for platform in platforms]
    launch_rows = []
    summaries = []
    for left, right in hardware_pairs + ila_pairs:
        a, b = all_rows[left], all_rows[right]
        if a.keys() != b.keys():
            raise ValueError(f"Scenario mismatch: {left}, {right}")
        modes = defaultdict(list)
        for key in sorted(a):
            a_core, a_drain, reads, writes, checksum = a[key]
            b_core, b_drain, *identity = b[key]
            if identity != [reads, writes, checksum]:
                raise ValueError(f"Traffic or checksum mismatch: {left}, {right}, {key}")
            accesses = reads + writes
            percent = 100 * (b_core - a_core) / a_core
            launch_rows.append((left, right, *key, accesses, checksum,
                                a_core, b_core, a_drain, b_drain, f"{percent:.6f}"))
            values = (a_core / accesses, b_core / accesses, percent, b_core - a_core)
            modes[key[0]].append(values)
            modes["all"].append(values)
        for mode, values in sorted(modes.items()):
            a_cpa, b_cpa, percentages, deltas = zip(*values)
            stats = (median(a_cpa), median(b_cpa),
                     min(percentages), median(percentages), max(percentages))
            summaries.append((left, right, mode, len(values),
                              *(f"{value:.6f}" for value in stats),
                              sum(delta > 0 for delta in deltas), deltas.count(0),
                              sum(delta < 0 for delta in deltas)))

    write_tsv(output / "paired-launches.tsv",
              ("reference", "candidate", *compare.KEYS, "logical_accesses", "checksum",
               "reference_core", "candidate_core", "reference_drain", "candidate_drain",
               "candidate_core_delta_pct"), launch_rows)
    write_tsv(output / "paired-summary.tsv",
              ("reference", "candidate", "mode", "pairs", "reference_median_cycles_per_access",
               "candidate_median_cycles_per_access", "delta_pct_min", "delta_pct_median",
               "delta_pct_max", "candidate_more_cycles", "same_cycles", "candidate_fewer_cycles"), summaries)

    for platform, (left, right) in zip(platforms, ila_pairs):
        with (output / f"{platform}-base-vs-ila.tsv").open("w") as stream:
            subprocess.run([sys.executable, "-B", str(comparison), "--base-run", str(runs / left),
                            "--ila-run", str(runs / right)], stdout=stream, check=True)
    with (output / "u280-ddr-vs-u55c-hbm.tsv").open("w") as stream:
        subprocess.run([sys.executable, "-B", str(comparison), str(runs / "u280-ddr-base"),
                        "--u55c-run", str(runs / "u55c-hbm-base")], stdout=stream, check=True)


if __name__ == "__main__":
    snapshot = Path(sys.argv[1]).resolve()
    output = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else snapshot / "analysis"
    output.mkdir(parents=True, exist_ok=True)
    measure(snapshot, output)
