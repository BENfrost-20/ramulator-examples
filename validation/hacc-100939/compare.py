#!/usr/bin/env python3
"""Compare the ordered simulator AXI trace with the qualified hardware intervals."""
import argparse
from collections import defaultdict
from pathlib import Path

from analyze import HERE, rows, write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=HERE / "evidence")
    args = parser.parse_args()
    hardware = rows(args.output / "hardware.tsv", "\t")
    transactions = rows(args.output / "hardware-transactions.tsv", "\t")
    results, matched = [], []
    for target in dict.fromkeys(row["target"] for row in hardware):
        sim = {row["id"]: row for row in rows(args.work / f"{target}.tsv", "\t")}
        sim_transactions = defaultdict(list)
        for row in rows(args.work / f"{target}-transactions.tsv", "\t"):
            sim_transactions[row["id"]].append(row)
        for host in (row for row in hardware if row["target"] == target):
            mode = host["mode"]
            test = sim[mode]
            hw_tx = [row for row in transactions if (row["target"], row["mode"]) == (target, mode)]
            model_tx = sim_transactions[mode]
            if len(hw_tx) != len(model_tx):
                raise ValueError(f"{target}/{mode}: transaction count mismatch")
            core_delta = int(test["core_cycles"]) - int(host["core_cycles"])
            drain_delta = int(test["drain_cycles"]) - int(host["drain_cycles"])
            results.append(dict(target=target, mode=mode, hw_core=host["core_cycles"],
                                sim_core=test["core_cycles"], sim_minus_hw_core=core_delta,
                                hw_drain=host["drain_cycles"], sim_drain=test["drain_cycles"],
                                sim_minus_hw_drain=drain_delta, checksum=test["checksum"]))
            for observed, predicted in zip(hw_tx, model_tx):
                if any(observed[key] != predicted[key] for key in ("kind", "a_addr", "a_wstrb")):
                    raise ValueError(f"{target}/{mode}: ordered transaction identity mismatch")
                c_ns = observed["c_latency_ns"]
                matched.append(dict(**observed, sim_a_latency_ns=predicted["L_A_ns"],
                                    sim_minus_hw_a_ns=round(float(predicted["L_A_ns"]) -
                                                            float(observed["a_latency_ns"]), 6),
                                    sim_c_latency_ns=predicted["L_C_ns"],
                                    sim_minus_hw_c_ns=round(float(predicted["L_C_ns"]) -
                                                            float(c_ns), 6) if c_ns else ""))
    write(args.output / "cycle-comparison.tsv", results)
    write(args.output / "transaction-comparison.tsv", matched)
    print(f"{len(results)} replay cases and {len(matched)} ordered AXI transaction identities matched")


if __name__ == "__main__":
    main()
