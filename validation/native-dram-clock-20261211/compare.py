"""Recompute paired mean absolute percentage errors for identical acquisitions."""
import csv
from pathlib import Path
from statistics import mean
import sys

ROOT = Path(__file__).resolve().parent


def read(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def write(path, records):
    with path.open("w", newline="") as stream:
        out = csv.DictWriter(stream, fieldnames=records[0], delimiter="\t")
        out.writeheader()
        out.writerows(records)


def ape(sim, observed):
    return abs(float(sim) - float(observed)) / float(observed) * 100


def main():
    outputs = Path(sys.argv[1])
    summary, cases = [], []
    for board in sys.argv[2:]:
        archived = ROOT / "inputs" / board
        run = outputs / f"{board}-run"
        u250 = board == "u250-ddr"
        hist = {r["mode"]: r for r in read(archived / "cycle-comparison.tsv")
                if not u250 or r["profile"] == "updated"}
        actual = {r["mode"]: r for r in read(archived / "hardware.tsv")}
        latest = read(run / "cycles.tsv")
        assert {r["mode"] for r in latest} == set(hist) == set(actual) and len(latest) == 7
        rows = []
        for new in latest:
            mode = new["mode"]
            for name in ("core", "drain"):
                hardware = int(actual[mode][f"{name}_cycles"])
                old = int(hist[mode][f"sim_{name}" + ("_cycles" if u250 else "")])
                current = int(new[f"{name}_cycles"])
                rows.append(dict(board=board, mode=mode, metric=name, hardware=hardware,
                                 baseline=old, production=current, baseline_ape_pct=ape(old, hardware),
                                 production_ape_pct=ape(current, hardware)))
        cases.extend(rows)
        old_a = {}
        for r in read(archived / "transaction-comparison.tsv"):
            if u250 and (r["profile"] != "updated" or r["channel"] == "AW"):
                continue
            old_a[r["mode"], r["kind"], int(r["index"])] = float(r["sim_A_ns" if u250 else "sim_a_latency_ns"])
        current_a = read(run / "transactions.tsv")
        assert set(old_a) == {(r["mode"], r["kind"], int(r["index"])) for r in current_a}
        for m in ("core", "drain", "AXI A", "AXI A read", "AXI A write"):
            if m in ("core", "drain"):
                pairs = [(r["baseline_ape_pct"], r["production_ape_pct"]) for r in rows if r["metric"] == m]
            else:
                pairs = [
                    (ape(old_a[r["mode"], r["kind"], int(r["index"])], r["hardware_a_ns"]),
                     ape(r["simulation_a_ns"], r["hardware_a_ns"]))
                    for r in current_a if m == "AXI A" or m.endswith(" " + r["kind"])]
            first, second = map(mean, zip(*pairs))
            summary.append(dict(board=board, metric=m, matched=len(pairs), baseline_mape_pct=first,
                                production_mape_pct=second, delta_pp=second-first))
            print(f"{board:10} {m:12} {len(pairs):2} {first:8.3f}% {second:8.3f}% {second-first:+8.3f} pp")
    write(outputs / "mape.tsv", summary)
    write(outputs / "cycles-compared.tsv", cases)


if __name__ == "__main__":
    main()
