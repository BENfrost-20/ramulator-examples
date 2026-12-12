#!/usr/bin/env python3
"""Compare test cycles, AXI intervals and marker-bounded directional transport."""
import json
from collections import defaultdict
from statistics import mean

from analyze import HERE, A_PERIOD, C_PERIOD, prior


def ape(predicted, measured):
    delta = abs(predicted - measured)
    return 0.0 if delta < 1e-6 else 100 * delta / measured


def interval_ape(predicted, low, high):
    endpoints = (ape(predicted, low), ape(predicted, high))
    minimum = 0.0 if low <= predicted <= high else min(endpoints)
    return minimum, max(endpoints)


def main():
    out = HERE / "evidence"
    hardware = {r["mode"]: r for r in prior.rows(out / "hardware.tsv", "\t")}
    observed = {(r["mode"], r["kind"], r["index"]): r
                for r in prior.rows(out / "hardware-transactions.tsv", "\t")}
    direction = {(r["mode"], r["kind"], r["index"], r["request_channel"]): r
                 for r in prior.rows(out / "directional-latencies.tsv", "\t")}
    summaries, cycle_rows, matched_rows = {}, [], []
    for label, cp in (("baseline", 3.332), ("updated", C_PERIOD)):
        metrics = defaultdict(list)
        for sim in prior.rows(out / f"{label}-cycles.tsv", "\t"):
            hw = hardware[sim["id"]]
            row = dict(profile=label, mode=sim["id"])
            for counter in ("core_cycles", "drain_cycles"):
                predicted, measured = int(sim[counter]), int(hw[counter])
                row.update({f"hw_{counter}": measured, f"sim_{counter}": predicted,
                            f"ape_{counter}_percent": ape(predicted, measured)})
                metrics[counter].append(ape(predicted, measured))
            cycle_rows.append(row)
        simulation = prior.rows(out / f"{label}-transactions.tsv", "\t")
        keys = [(r["id"], r["kind"], r["index"]) for r in simulation]
        if len(set(keys)) != len(observed) or set(keys) != set(observed):
            raise ValueError(f"{label}: missing or duplicate transaction identity")
        for sim, key in zip(simulation, keys):
            hw = observed[key]
            if any(sim[field] != hw[field] for field in ("a_addr", "a_wstrb")):
                raise ValueError(f"{label}/{key}: address or strobe differs")
            for axis in ("A", "C"):
                metrics[axis].append(ape(float(sim[f"L_{axis}_ns"]), float(hw[f"L_{axis}_ns"])))
            c_w, c_req, c_resp = (float(sim[name]) * cp for name in ("c_w", "c_req", "c_resp"))
            a_w, a_req, a_resp = (float(sim[name]) * A_PERIOD for name in ("a_w", "a_req", "a_resp"))
            channels = (("AR", a_req, c_req),) if key[1] == "read" else (
                ("AW", a_req, c_req), ("W", a_w, c_w))
            for channel, aa, cc in channels:
                bounds = direction[(*key, channel)]
                row = dict(profile=label, mode=key[0], kind=key[1], index=key[2],
                           channel=channel, hw_A_ns=hw["L_A_ns"], sim_A_ns=sim["L_A_ns"],
                           hw_C_ns=hw["L_C_ns"], sim_C_ns=sim["L_C_ns"])
                for leg, predicted in (("forward", cc - aa), ("return", a_resp - c_resp)):
                    low, high = (float(bounds[f"{leg}_{edge}_ns"]) for edge in ("min", "max"))
                    middle = (low + high) / 2
                    lower, upper = interval_ape(predicted, low, high)
                    row.update({f"hw_{leg}_min_ns": low, f"hw_{leg}_max_ns": high,
                                f"sim_{leg}_ns": predicted,
                                f"ape_{leg}_midpoint_percent": ape(predicted, middle),
                                f"ape_{leg}_min_percent": lower, f"ape_{leg}_max_percent": upper})
                    # Count each transaction's return once: AR for reads, W for writes.
                    if channel != "AW":
                        for suffix, value in (("midpoint", ape(predicted, middle)),
                                              ("min", lower), ("max", upper)):
                            metrics[f"{key[1]}_{leg}_{suffix}"].append(value)
                matched_rows.append(row)
        summaries[label] = {name + "_mape_percent": mean(values) for name, values in metrics.items()}
    prior.write(out / "cycle-comparison.tsv", cycle_rows)
    prior.write(out / "transaction-comparison.tsv", matched_rows)
    (out / "metrics.json").write_text(json.dumps(summaries, indent=2) + "\n")
    print(json.dumps(summaries, indent=2))


if __name__ == "__main__":
    main()
