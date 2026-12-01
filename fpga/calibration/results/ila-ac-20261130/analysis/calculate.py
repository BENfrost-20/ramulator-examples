"""Recompute per-transaction A/C latency from the archived HACC ILA captures."""
from collections import defaultdict
import argparse
import csv
from pathlib import Path
import statistics
import sys


SNAPSHOTS = ("ila-ramcal-20261130", "ila-ramcal-99877")
TARGETS = ("u280-hbm-ila", "u280-ddr-ila", "u55c-hbm-ila")
METRICS = ("L_A_ns", "L_C_ns", "A_minus_C_ns")
NATIVE = ("L_A_cycles", "L_C_cycles", "A_minus_C_a_cycles", "A_minus_C_c_cycles")


def export(path, fields, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fields, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: f"{value:.6f}" if isinstance(value, float) else value
                             for key, value in row.items()})


def summarize(groups):
    for key, samples in groups.items():
        eligible = [row for row in samples if not row["exclusions"]]
        used = eligible or samples
        row = dict(key)
        row.update(captures=len({(r["snapshot"], r["target"], r["case"]) for r in samples}),
                   pairs=len(samples), qualified=len(eligible),
                   basis="qualified" if eligible else "descriptive",
                   lost=0)
        for field in (*METRICS, *NATIVE):
            values = [r[field] for r in used]
            row.update({f"{field}_min": min(values), f"{field}_p50": statistics.median(values),
                        f"{field}_max": max(values)})
        yield row


def collect(root):
    source = root / "ila-ramcal-99877"
    sys.path[:0] = [str(source), str(source / "provenance")]
    from analyze import CASES, verified_capture
    from validation.axi_monitor import analyze
    from validation.transport import analyze_transport, read_events

    transactions = []
    for snapshot in SNAPSHOTS:
        for target in TARGETS:
            for label in CASES:
                folder = root / snapshot / target / label
                if not folder.is_dir():
                    continue
                result = verified_capture(folder, CASES[label], read_events, analyze, analyze_transport)
                case = result["case"]
                events = {tap: list(read_events(folder / f"{tap}.jsonl")) for tap in "ac"}
                expected_reads, expected_writes = CASES[label][-2:]
                transport = result["transport"]
                if case["mode"] == "read4":
                    if any(result["tap"][tap]["peak_outstanding"]["read"] != 1 for tap in "ac"):
                        raise ValueError(f"{folder}: overlapping read4 requires per-tap analysis")
                    config = {"window_id": f"{snapshot}/{target}/{label}",
                              "c_to_a_offset_bytes": case["bank_base_bytes"],
                              "a": {"period_ps": "10000", "data_bytes": 4},
                              "c": {"period_ps": case["tap_c_period_ps"],
                                    "data_bytes": case["tap_c_data_bytes"]}}
                    transport = analyze_transport(events["a"], events["c"], config,
                                                  local_only=True, same_launch=True,
                                                  expect_reads=expected_reads,
                                                  expect_writes=expected_writes)
                if not transport or len(transport["samples"]) != expected_reads + expected_writes:
                    raise ValueError(f"{folder}: incomplete pairing")

                by_cycle = {tap: {event["cycle"]: event for event in events[tap]} for tap in "ac"}
                for index, sample in enumerate(transport["samples"], 1):
                    measure = sample["round_trip"]
                    read = sample["kind"] == "read"
                    row = {
                        "snapshot": snapshot, "booking": case["booking"], "target": target,
                        "case": label, "kind": sample["kind"], "transaction": index,
                        "words": case["words"], "iterations": case["operations"],
                        "stride_words": case["stride"], "seed": case["seed"],
                        "uuid": case["xclbin_uuid"], "period_a_ps": "10000",
                        "period_c_ps": case["tap_c_period_ps"], "lost": 0,
                        "L_A_cycles": measure["a_cycles"], "L_C_cycles": measure["c_cycles"],
                        "L_A_ns": measure["a_ns"], "L_C_ns": measure["c_ns"],
                        "A_minus_C_ns": measure["interconnect_ns"],
                        "A_minus_C_a_cycles": measure["interconnect_a_cycles"],
                        "A_minus_C_c_cycles": measure["interconnect_c_cycles"],
                        "exclusions": ",".join(measure["excluded"]),
                    }
                    for tap in "ac":
                        clocks = sample[f"{tap}_cycles"]
                        request = clocks["request"]["accepted"]
                        data = clocks.get("data", {}).get("accepted")
                        row[f"{tap}_addr"] = hex(by_cycle[tap][request]["ar" if read else "aw"]["addr"])
                        row[f"{tap}_ar_or_aw_cycle"] = request
                        row[f"{tap}_w_cycle"] = "" if read else data
                        row[f"{tap}_first_r_or_b_valid_cycle"] = clocks["response"]["valid"]
                        row[f"{tap}_wstrb"] = "" if read else hex(by_cycle[tap][data]["w"]["strb"])
                    transactions.append(row)
    return transactions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    results = collect(args.captures.resolve())
    per_launch, pooled = defaultdict(list), defaultdict(list)
    for row in results:
        fields = ("target", "case", "kind")
        pooled[tuple((key, row[key]) for key in fields)].append(row)
        per_launch[tuple((key, row[key]) for key in ("snapshot", "booking", *fields))].append(row)
    args.output.mkdir(parents=True, exist_ok=True)
    export(args.output / "transazioni.tsv", list(results[0]), results)
    for name, groups in (("per-lancio.tsv", per_launch), ("per-pattern.tsv", pooled)):
        rows = list(summarize(groups))
        export(args.output / name, list(rows[0]), rows)


if __name__ == "__main__":
    main()
