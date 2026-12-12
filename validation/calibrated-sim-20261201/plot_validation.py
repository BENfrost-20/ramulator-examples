#!/usr/bin/env python3
"""Compare matched HACC and Verilator runs and render the validation figures."""
import argparse
import csv
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

BOOKING = "ila-ramcal-99877"
MODES = ("repeat", "chase", "stride", "word-write", "byte-write", "mixed", "read4")
TARGETS = {"u280_hbm": "u280-hbm", "u280_ddr4": "u280-ddr", "u55c_hbm": "u55c-hbm"}

TITLES = {"u280_hbm": "U280 HBM", "u280_ddr4": "U280 DDR4", "u55c_hbm": "U55C HBM"}
HW = "#2456a6"
SIM = "#bd4c23"
BASELINE = "#6b7280"
METRICS = {"L_A_ns": ("Tap A", "L_A"), "L_C_ns": ("Tap C", "L_C"),
           "A_minus_C_ns": ("Tap A − Tap C", "A_minus_C")}
PERIODS = {"u280_hbm": 20 / 9, "u280_ddr4": 3.332, "u55c_hbm": 20 / 9}


def read_csv(path, delimiter=","):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def write_tsv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys(), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def clock_period(target, metric):
    return PERIODS[target] if metric == "L_C_ns" else 10


def add_units(rows, metric):
    for row in rows:
        period = clock_period(row["target"], metric)
        row["metric"] = metric
        row["cycle_basis"] = "Tap C native" if metric == "L_C_ns" else "Tap A equivalent"
        for key in ("hw", "sim"):
            row[f"{key}_ns"] = row[key]
            row[f"{key}_cycles"] = row[key] = row[key] / period
    return rows


def summary(rows, fields):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[field] for field in fields)].append(row)
    for key, group in sorted(groups.items()):
        hw, sim = (np.array([row[k] for row in group]) for k in ("hw", "sim"))
        hcy, scy = (np.array([row[k] for row in group]) for k in ("hw_cycles", "sim_cycles"))
        valid = hw != 0
        pct = 100 * (sim[valid] - hw[valid]) / hw[valid]
        record = {**dict(zip(fields, key)), "samples": len(group),
                  "nonzero_hw": int(valid.sum()),
                  "mae_primary_unit": np.abs(sim - hw).mean(),
                  "median_absolute_error_primary_unit": np.median(np.abs(sim - hw)),
                  "mae_cycles": np.abs(scy - hcy).mean(),
                  "median_absolute_error_cycles": np.median(np.abs(scy - hcy)),
                  "median_signed_pct": np.median(pct) if len(pct) else "",
                  "mape_pct": np.abs(pct).mean() if len(pct) else "",
                  "wasserstein_cycles": np.abs(np.sort(scy) - np.sort(hcy)).mean()}
        if "hw_ns" in group[0]:
            hns, sns = (np.array([row[k] for row in group]) for k in ("hw_ns", "sim_ns"))
            record.update(mae_ns=np.abs(sns - hns).mean(),
                          median_absolute_error_ns=np.median(np.abs(sns - hns)),
                          wasserstein_ns=np.abs(np.sort(sns) - np.sort(hns)).mean())
        for name, values, cyc in (("hw", hw, hcy), ("sim", sim, scy)):
            for label, q in (("p10", .1), ("median", .5), ("p90", .9), ("max", 1)):
                record[f"{name}_{label}"] = np.quantile(values, q)
                record[f"{name}_{label}_cycles"] = np.quantile(cyc, q)
                if "hw_ns" in group[0]:
                    record[f"{name}_{label}_ns"] = np.quantile(hns if name == "hw" else sns, q)
        yield record


def ila_compatible(hardware, sim):
    period_c = float(Fraction(hardware["period_c_ps"]))
    row = dict(hardware)
    row.update(snapshot="sim-calibrated-20261201", booking="", uuid="", lost=0, exclusions="")
    row.update({key: sim[key] for key in (*METRICS, "L_A_cycles", "L_C_cycles")})
    delta = float(sim["A_minus_C_ns"])
    row.update(A_minus_C_a_cycles=delta / 10, A_minus_C_c_cycles=delta * 1000 / period_c)
    for tap in "ac":
        row[f"{tap}_addr"] = sim[f"{tap}_addr"]
        row[f"{tap}_ar_or_aw_cycle"] = sim[f"{tap}_req"]
        row[f"{tap}_first_r_or_b_valid_cycle"] = sim[f"{tap}_resp"]
        if row["kind"] == "write":
            row[f"{tap}_w_cycle"] = sim[f"{tap}_w"]
            row[f"{tap}_wstrb"] = "0x" + sim[f"{tap}_wstrb"]
    return row


def compare_transactions(archive, runs):
    hw = defaultdict(list)
    for row in read_csv(archive, "\t"):
        if row["snapshot"] == BOOKING:
            hw[row["target"], row["case"], row["kind"]].append(row)
    paired, ila_rows = [], []
    for target, label in TARGETS.items():
        for variant in ("model", "baseline", "split25", "split75"):
            traces = defaultdict(list)
            for row in read_csv(runs / f"{target}-{variant}-transactions.tsv", "\t"):
                traces[row["id"], row["kind"]].append(row)
            target_cases = {(case, kind) for b, case, kind in hw if b == label + "-ila"}
            if traces.keys() != target_cases:
                raise ValueError(f"{target}/{variant}: transaction cases differ")
            for (case, kind), sims in traces.items():
                samples = hw[label + "-ila", case, kind]
                if len(samples) != len(sims):
                    raise ValueError(f"{target}/{variant}/{case}/{kind}: transaction count differs")
                for h, s in zip(samples, sims):
                    for tap in ("a", "c"):
                        if int(h[f"{tap}_addr"], 16) != int(s[f"{tap}_addr"], 16):
                            raise ValueError(f"{target}/{variant}/{case}: {tap.upper()} address differs")
                        if kind == "write" and int(h[f"{tap}_wstrb"], 16) != int(s[f"{tap}_wstrb"], 16):
                            raise ValueError(f"{target}/{variant}/{case}: {tap.upper()} WSTRB differs")
                    if variant == "model":
                        ila_rows.append(ila_compatible(h, s))
                    paired.append(dict(target=target, variant=variant, case=case, kind=kind,
                                       transaction=h["transaction"], exclusions=h["exclusions"],
                                       **{f"hw_{metric}": float(h[metric]) for metric in METRICS},
                                       **{f"sim_{metric}": float(s[metric]) for metric in METRICS}))
    return paired, ila_rows


def compare_cycles(runs):
    paired = []
    skip = ("split25", "split75")
    for target in TARGETS:
        hw = {r["id"]: r for r in read_csv(runs / f"{target}-hardware.tsv", "\t")}
        for variant in ("model", "baseline", *skip):
            for sim in read_csv(runs / f"{target}-{variant}.tsv", "\t"):
                row = hw[sim["id"]]
                accesses = int(row["logical_reads"]) + int(row["logical_writes"])
                hardware, model = (int(r["core_cycles"]) / accesses for r in (row, sim))
                paired.append(dict(target=target, variant=variant, **row,
                                   logical_accesses=accesses, sim_core_cycles=sim["core_cycles"],
                                   sim_drain_cycles=sim["drain_cycles"], hw=hardware, sim=model,
                                   hw_cycles=hardware, sim_cycles=model,
                                   error_pct=100 * (model / hardware - 1)))
    return paired


def split_sensitivity(transactions, launches):
    core = {(r["target"], r["id"], r["variant"]): r for r in launches if r["set"] == "ila"}
    per_tx = defaultdict(dict)
    for r in transactions:
        if r["variant"] != "baseline":
            per_tx[r["target"], r["case"], r["kind"], r["transaction"]][r["variant"]] = r
    rows = []
    variants = ("split25", "model", "split75")
    for (target, case, kind, tx), by_variant in per_tx.items():
        row = dict(target=target, case=case, kind=kind, transaction=tx)
        for field in (*METRICS, "core_cycles"):
            values = [int(core[target, case, v]["sim_core_cycles"]) if field == "core_cycles"
                      else by_variant[v][f"sim_{field}"] / clock_period(target, field) for v in variants]
            stem = field.replace("_ns", "_cycles")
            for split, value in zip((25, 50, 75), values):
                row[f"{stem}_forward_{split}pct"] = value
            row[f"{stem}_range"] = max(values) - min(values)
        rows.append(row)
    return rows


def save(fig, directory, name):
    fig.savefig(directory / f"{name}.pdf", bbox_inches="tight")
    plt.close(fig)


def dist_plots(paired, directory):
    groups = defaultdict(list)
    for row in paired:
        if row["variant"] == "model":
            groups[row["target"], row["case"], row["kind"]].append(row)
    for target in TARGETS:
        cases = [(case, kind, v) for (board, case, kind), v in sorted(groups.items())
                 if board == target]
        for metric, (title, fname) in METRICS.items():
            fig, axes = plt.subplots(len(cases), 3, figsize=(11.5, 1.68 * len(cases)),
                                     layout="constrained")
            fig.suptitle(f"{TITLES[target]} · {title} · HACC ILA vs calibrated simulation", fontsize=16)
            for i, (case, kind, samples) in enumerate(cases):
                hist, cdf, box = axes[i]
                period = clock_period(target, metric)
                values = [[r[f"{source}_{metric}"] / period for r in samples] for source in ("hw", "sim")]
                low, high = min(map(min, values)), max(map(max, values))
                pad = max(.5, (high - low) * .1)
                bins = np.linspace(low - pad, high + pad, 14)
                annotation = " †" if any(r["exclusions"] for r in samples) else ""
                hist.set_ylabel(f"{case}\n{kind} (n={len(samples)}){annotation}", size=8)
                for data, color, label in zip(values, (HW, SIM), ("HACC", "Simulation")):
                    hist.hist(data, bins=bins, color=color, alpha=.42, label=label)
                    ordered = sorted(data)
                    cdf.step([low - pad, *ordered, high + pad], [0, *np.arange(1, len(data) + 1)
                             / len(data), 1], where="post", color=color, lw=1.5)
                    cdf.axvline(np.median(data), color=color, lw=.9, ls=":")
                plot = box.boxplot(values, vert=False, patch_artist=True, widths=.55)
                for artists, color, data, y in zip(plot["boxes"], (HW, SIM), values, (1, 2)):
                    artists.set_facecolor(color)
                    artists.set_alpha(.35)
                    box.scatter(data, [y] * len(data), s=6, color=color, alpha=.65)
                    box.annotate(f"{np.median(data):.2f}", (np.median(data), y),
                                 xytext=(3, 5), textcoords="offset points", size=7, color=color)
                box.set_yticks([1, 2], ["HACC", "Sim"])
                cdf.set_yticks([0, .5, 1])
                for ax in (hist, cdf, box):
                    ax.set_xlim(low - pad, high + pad)
                    ax.grid(alpha=.22, axis="x")
                    ax.tick_params(labelsize=8)
            for ax, title in zip(axes[0], ("Histogram", "Empirical CDF", "Boxplot and median")):
                ax.set_title(title, fontsize=11)
            basis = {"L_C_ns": "Native controller cycles", "L_A_ns": "Kernel cycles",
                     "A_minus_C_ns": "Equivalent kernel cycles"}[metric]
            for ax in axes[-1]:
                ax.set_xlabel(basis)
            axes[0, 0].legend(fontsize=8, loc="best")
            if any(r["exclusions"] for _, _, rows in cases for r in rows):
                fig.supxlabel("† Hardware write intervals include W-channel backpressure.", fontsize=9)
            save(fig, directory, f"{target}-{fname}")


def board_gap(sweep):
    groups = defaultdict(dict)
    for r in sweep:
        if r["target"] in ("u280_hbm", "u280_ddr4"):
            key = tuple(r[k] for k in ("variant", "hardware_variant", "mode", "words",
                                       "operations", "stride_words", "seed", "repetition"))
            groups[key][r["target"]] = r
    rows = []
    for key, pair in groups.items():
        if len(pair) != 2:
            raise ValueError(f"U280 sweep matrix differs at {key}")
        h, d = (pair[b] for b in ("u280_hbm", "u280_ddr4"))
        rows.append(dict(variant=key[0], hardware_variant=key[1], mode=key[2],
                         words=key[3], operations=key[4], stride_words=key[5], seed=key[6],
                         repetition=key[7], hw_gap_pct=100 * (d["hw"] / h["hw"] - 1),
                         sim_gap_pct=100 * (d["sim"] / h["sim"] - 1)))
    return rows


def sweep_plots(pairs, gaps, directory):
    # Base hardware is the primary validation set. The native ILA image is
    # included as a separate comparator in the evidence and metric tables.
    base = [r for r in pairs if r["hardware_variant"] == "base"]
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.5), layout="constrained")
    colors = dict(zip(MODES, plt.get_cmap("tab10").colors))
    for target, ax in zip(TARGETS, axes):
        samples = [r for r in base if r["target"] == target and r["variant"] == "model"]
        lo = max(0, min(min(r["hw"], r["sim"]) for r in samples) - 2)
        hi = max(max(r["hw"], r["sim"]) for r in samples) + 2
        x = np.linspace(lo, hi, 100)
        for pct, shade in ((.10, "#e5e7eb"), (.05, "#cbd5e1")):
            ax.fill_between(x, x * (1 - pct), x * (1 + pct), color=shade, label=f"±{int(pct*100)}%")
        ax.plot(x, x, color="#334155", lw=1)
        for mode, color in colors.items():
            group = [r for r in samples if r["mode"] == mode]
            ax.scatter([r["hw"] for r in group], [r["sim"] for r in group], color=color,
                       s=14, alpha=.67, label=mode)
        ax.set(title=TITLES[target], xlabel="HACC core cycles per access", xlim=(lo, hi),
               ylim=(lo, hi), aspect="equal")
        ax.grid(alpha=.22)
    axes[0].set_ylabel("Simulated core cycles per access")
    axes[-1].legend(fontsize=7, ncol=2)
    save(fig, directory, "sweep-paired-scatter")

    fig, axes = plt.subplots(1, 3, figsize=(14, 4.7), layout="constrained", sharey=True)
    for target, ax in zip(TARGETS, axes):
        for variant, color, shift in (("baseline", BASELINE, -.17), ("model", SIM, .17)):
            pos = np.arange(len(MODES)) + shift
            data = [[r["error_pct"] for r in base if r["target"] == target
                     and r["variant"] == variant and r["mode"] == mode] for mode in MODES]
            ax.boxplot(data, positions=pos, widths=.25, patch_artist=True,
                       boxprops={"facecolor": color, "alpha": .55},
                       medianprops={"color": "#111827"}, flierprops={"markersize": 2})
            ax.plot([], [], color=color, label=variant)
        ax.axhline(0, color="#475569", lw=1)
        ax.set_xticks(range(len(MODES)), MODES, rotation=35, ha="right")
        ax.set_title(TITLES[target])
        ax.grid(alpha=.22, axis="y")
    axes[0].set_ylabel("(Sim / HACC − 1) × 100 (%)")
    axes[-1].legend()
    save(fig, directory, "sweep-relative-error")

    fig, ax = plt.subplots(figsize=(9, 4.4), layout="constrained")
    select = [r for r in gaps if r["hardware_variant"] == "base" and r["variant"] == "model"]
    for field, color, offset, title in (("hw_gap_pct", HW, -.17, "HACC"),
                                         ("sim_gap_pct", SIM, .17, "Calibrated")):
        data = [[r[field] for r in select if r["mode"] == mode] for mode in MODES]
        ax.boxplot(data, positions=np.arange(len(MODES)) + offset, widths=.25, patch_artist=True,
                   boxprops={"facecolor": color, "alpha": .5},
                   medianprops={"color": "#111827"}, flierprops={"markersize": 3})
        ax.plot([], [], color=color, label=title)
    ax.set_xticks(range(len(MODES)), MODES, rotation=25, ha="right")
    ax.set_ylabel("DDR4 / HBM − 1, core cycles per access (%)")
    ax.axhline(0, color="#475569", lw=1)
    ax.grid(alpha=.22, axis="y")
    ax.legend()
    save(fig, directory, "sweep-u280-ddr4-vs-hbm")


def latency_figures(pairs, directory):
    calib = [r for r in pairs if r["variant"] == "model"]
    cases = sorted({(r["case"], r["kind"]) for r in calib})
    fig, axes = plt.subplots(2, 2, sharex=True, sharey=True, figsize=(13.2, 7),
                             layout="constrained")
    for ax, (target, source) in zip(axes.flat, ((t, s) for t in TARGETS if t != "u55c_hbm"
                                               for s in ("hw", "sim"))):
        rows = [[r for r in calib if r["target"] == target and (r["case"], r["kind"]) == case]
                for case in cases]
        native = [np.median([r[f"{source}_L_C_ns"] / 10 for r in group]) for group in rows]
        transport = [np.median([r[f"{source}_A_minus_C_ns"] / 10 for r in group]) for group in rows]
        ax.bar(range(len(cases)), native, color="#2b8a78", label="Tap C")
        ax.bar(range(len(cases)), transport, bottom=native, color="#dab34c", label="A − C")
        ax.set_title(f"{TITLES[target]} · {'HACC' if source == 'hw' else 'Simulation'}")
        ax.set_xticks(range(len(cases)), [f"{c} ({k[0]})" for c, k in cases], rotation=30,
                      ha="right", fontsize=8)
        ax.grid(alpha=.22, axis="y")
    for ax in axes[:, 0]:
        ax.set_ylabel("Median component (kernel cycles)")
    axes[0, 1].legend(fontsize=8)
    fig.supxlabel("Tap C is converted to 100 MHz kernel cycles for addition. HBM write intervals are descriptive.",
                  fontsize=9)
    save(fig, directory, "u280-latency-decomposition")

    fig, axes = plt.subplots(1, 3, figsize=(12.5, 4), layout="constrained", sharey=True)
    labels = ("repeat", "stride-small", "stride-wide")
    for target, ax in zip(TARGETS, axes):
        for source, color, marker, lbl in (("hw", HW, "o", "HACC"), ("sim", SIM, "s", "Simulation")):
            dist = [[r[f"{source}_L_C_ns"] / PERIODS[target] for r in calib
                     if r["target"] == target and r["case"] == key] for key in labels]
            med = [np.median(v) for v in dist]
            ax.plot(range(3), med, marker=marker, color=color,
                    label=f"{lbl} (Δ {med[-1] - med[0]:+.1f} cycles)")
            for i, values in enumerate(dist):
                ax.scatter([i] * len(values), values, s=12, color=color, alpha=.4)
        ax.set_title(TITLES[target])
        ax.set_xticks(range(3), ("Repeat", "4 B", "64 KiB"))
        ax.set_xlabel("AXI address stride")
        ax.legend(fontsize=7)
        ax.grid(alpha=.22)
    axes[0].set_ylabel("Read latency at Tap C (native cycles)")
    save(fig, directory, "locality-repeat-stride")

    fig, axes = plt.subplots(2, 3, figsize=(12, 6), layout="constrained", sharey="row")
    for col, target in enumerate(TARGETS):
        sel = [r for r in calib if r["target"] == target and r["case"] in ("word-write", "byte-write")]
        for row, tap in enumerate(("L_A_ns", "L_C_ns")):
            ax = axes[row, col]
            for src, color, marker in (("hw", HW, "o"), ("sim", SIM, "x")):
                med = [np.median([r[f"{src}_{tap}"] / clock_period(target, tap)
                                  for r in sel if r["case"] == case])
                       for case in ("word-write", "byte-write")]
                ax.plot(range(2), med, color=color, marker=marker, linestyle="-" if src == "hw" else ":",
                        label="HACC" if src == "hw" else "Simulation")
            ax.set_xticks(range(2), ("Word write", "Byte write"))
            ax.grid(alpha=.22, axis="y")
        axes[0, col].set_title(TITLES[target])
    axes[0, 0].set_ylabel("Tap A · kernel cycles")
    axes[1, 0].set_ylabel("Tap C · native cycles")
    axes[0, -1].legend(fontsize=8)
    save(fig, directory, "word-write-vs-byte-write")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware-transactions", type=Path, required=True)
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    figures = args.output / "figures"
    figures.mkdir(exist_ok=True)
    tx, ila_rows = compare_transactions(args.hardware_transactions, args.runs)
    cyc = compare_cycles(args.runs)
    sweep = [r for r in cyc if r["set"] == "sweep"]
    gaps = board_gap(sweep)
    write_tsv(args.output / "matched-transactions.tsv", tx)
    write_tsv(args.output / "sim-transazioni.tsv", ila_rows)
    write_tsv(args.output / "matched-cycles.tsv", cyc)
    write_tsv(args.output / "serial-split-sensitivity.tsv", split_sensitivity(tx, cyc))
    latency_stats = []
    for metric in METRICS:
        values = [dict(row, hw=row[f"hw_{metric}"], sim=row[f"sim_{metric}"]) for row in tx]
        fields = ("target", "variant", "case", "kind", "metric", "cycle_basis", "exclusions")
        latency_stats.extend(summary(add_units(values, metric), fields))
    write_tsv(args.output / "latency-metrics.tsv", latency_stats)
    write_tsv(args.output / "cycle-metrics.tsv", list(summary(
        [dict(r, mode=r["id"] if r["set"] == "ila" else r["mode"]) for r in cyc],
        ("target", "set", "hardware_variant", "variant", "mode"))))
    dist_plots(tx, figures)
    latency_figures(tx, figures)
    if sweep:
        write_tsv(args.output / "sweep-u280-gap.tsv", gaps)
        write_tsv(args.output / "cycle-metrics-by-target.tsv", list(summary(
            sweep, ("target", "hardware_variant", "variant"))))
        sweep_plots(sweep, gaps, figures)


if __name__ == "__main__":
    main()
