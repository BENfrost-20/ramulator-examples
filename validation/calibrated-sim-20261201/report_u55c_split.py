#!/usr/bin/env python3
"""Compare the U55C read-split replays with the matched HACC counters."""
import argparse
from collections import defaultdict
from pathlib import Path
from statistics import mean

from run_campaign import MODES, read_csv, write_tsv


def indexed(rows):
    by_id = {row["id"]: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("Duplicate launch ID")
    return by_id


def compare(runs):
    target = "u55c_hbm"
    old_bridge, new_bridge = ((runs / f"{target}-{label}.bridge").read_text().split()
                              for label in ("control", "model"))
    if (old_bridge[1:3] != ["540000", "540000"] or
            new_bridge[1:3] != ["360000", "720000"] or
            old_bridge[:1] + old_bridge[3:] != new_bridge[:1] + new_bridge[3:]):
        raise ValueError("Expected the same bridge with only the U55C read split changed from 6/6 to 4/8")
    hardware, control, model = (indexed(read_csv(runs / f"{target}-{label}.tsv", "\t"))
                                for label in ("hardware", "control", "model"))
    if hardware.keys() != control.keys() or hardware.keys() != model.keys():
        raise ValueError("Incomplete U55C launch pairing")
    pairs = []
    for case, hw in hardware.items():
        prediction = (control[case], model[case])
        for sim in prediction:
            if (sim["status"] != "pass" or hw["status"] != "pass" or
                    (sim["checksum"], sim["reads"], sim["writes"]) !=
                    (hw["checksum"], hw["logical_reads"], hw["logical_writes"])):
                raise ValueError(f"Functional mismatch: {case}")
        if hw["mode"] in ("word-write", "byte-write") and control[case] != model[case]:
            raise ValueError(f"Read-only delay change altered a write-only test: {case}")
        count = int(hw["logical_reads"]) + int(hw["logical_writes"])
        core = int(hw["core_cycles"])
        drain = int(hw["drain_cycles"])
        if min(count, core, drain) <= 0:
            raise ValueError(f"Invalid hardware counters: {case}")
        row = dict(id=case, set=hw["set"], image=hw["hardware_variant"], mode=hw["mode"],
                   logical_accesses=count, hw_core_cycles=core, hw_drain_cycles=drain)
        for label, sim in zip(("control", "model"), prediction):
            for counter, observed in (("core", core), ("drain", drain)):
                simulated = int(sim[f"{counter}_cycles"])
                row[f"{label}_{counter}_cycles"] = simulated
                row[f"{label}_{counter}_error_pct"] = 100 * (simulated - observed) / observed
        pairs.append(row)
    return pairs


def metrics(rows):
    rec = {"launches": len(rows)}
    for label in ("control", "model"):
        for counter in ("core", "drain"):
            prefix = f"{label}_{counter}"
            errors = [row[f"{prefix}_error_pct"] for row in rows]
            rec[f"{prefix}_mape_pct"] = mean(map(abs, errors))
            rec[f"{prefix}_mean_signed_pct"] = mean(errors)
            rec[f"{prefix}_mae_per_access"] = mean(
                abs(row[f"{prefix}_cycles"] - row[f"hw_{counter}_cycles"]) / row["logical_accesses"]
                for row in rows)
    return rec


def summarize(pairs):
    groups = defaultdict(list)
    for row in pairs:
        subset = row["image"] if row["set"] == "sweep" else "ila-short"
        groups[subset].append(row)
        if row["set"] == "sweep":
            groups["sweep-combined"].append(row)
    output = []
    for subset in ("base", "ila", "sweep-combined", "ila-short"):
        rows = groups[subset]
        expected = {"base": 219, "ila": 219, "sweep-combined": 438, "ila-short": 9}[subset]
        if len(rows) != expected:
            raise ValueError(f"{subset}: expected {expected} hardware launches")
        for mode in (*MODES, "all"):
            matches = rows if mode == "all" else [row for row in rows if row["mode"] == mode]
            output.append(dict(subset=subset, mode=mode, **metrics(matches)))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    pairs = compare(args.runs)
    summary = summarize(pairs)
    args.output.mkdir(parents=True, exist_ok=False)
    write_tsv(args.output / "paired-launches.tsv", pairs)
    write_tsv(args.output / "metrics.tsv", summary)
    print("U55C HBM | matched HACC results | MAPE on core cycles")
    print("subset           mode         n    6/6 (%)    4/8 (%)   change (pp)")
    for r in summary:
        old, new = r["control_core_mape_pct"], r["model_core_mape_pct"]
        print(f'{r["subset"]:<16} {r["mode"]:<11} {r["launches"]:>3} {old:>10.3f} {new:>10.3f} {new-old:>12.3f}')
    modes = [r for r in summary if r["subset"] == "sweep-combined" and r["mode"] != "all"]
    print("Equal-weight mean across the seven modes (sweep): " +
          " -> ".join(f'{mean(r[f"{label}_core_mape_pct"] for r in modes):.3f}%'
                       for label in ("control", "model")))


if __name__ == "__main__":
    main()
