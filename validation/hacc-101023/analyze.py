#!/usr/bin/env python3
"""Qualify booking 101023 U250 AXI captures and bound directional transport."""
import argparse
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
spec = importlib.util.spec_from_file_location("prior_analysis", HERE.parent / "hacc-100939/analyze.py")
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
suite = prior.suite
A_PERIOD = 10.0
C_PERIOD = 10.0 / 3.0


def anchors(samples, decoded):
    launches = [(i - 1, samples[i][2]) for i in range(1, len(samples))
                if samples[i][2] != samples[i - 1][2]]
    if any(b[0] - a[0] != 255 for a, b in zip(launches, launches[1:])):
        raise ValueError("Unexpected marker launch period")
    frames = []
    for i, sample in enumerate(samples[:-12]):
        if not sample[3]:
            continue
        data = sum((x[4] | x[5] << 1) << (2 * j) for j, x in enumerate(samples[i:i + 13]))
        if data & (1 << 23):
            frames.append((i, (data >> 24) & 1))
    markers = decoded["controller_markers"]
    if len(frames) != len(markers):
        raise ValueError("Marker frame count differs")
    result = []
    for (frame, level), marker in zip(frames, markers):
        launch = next((entry for entry in reversed(launches) if entry[0] < frame), None)
        if launch is None:
            continue
        if launch[1] != level or result and launch[0] <= result[-1][0]:
            raise ValueError("Ambiguous marker pairing")
        result.append((launch[0], marker["first_sync_cycle"]))
    if (len(result) < 2 or result[0][1] > decoded["C"][0]["cycle"]
            or result[-1][1] < decoded["C"][-1]["cycle"]):
        raise ValueError("Markers must bracket the benchmark events")
    return result


def offset_interval(pairs, ap, cp, low, high):
    return (max(a * ap - c * cp + low for a, c in pairs),
            min(a * ap - c * cp + high + cp for a, c in pairs))


def analyze(capture):
    hardware, transactions, direction, clocks = [], [], [], []
    cases = {}
    manifest = None
    for results in sorted((capture / "runs").glob("*/results")):
        status, = prior.rows(results / "capture-status.tsv", "\t")
        mode = status["mode"]
        if status["exit_code"] != "0" or mode in cases:
            raise ValueError("Failed or duplicate capture")
        run = results / mode
        host, = prior.rows(run / f"{mode}.csv")
        if host["status"] != "pass" or (run / "ila/sampler-status.txt").read_text().strip() != "8":
            raise ValueError("Host or sampler qualification failed")
        current = json.loads((results / "manifest.json").read_text())
        if current["board"] != "xcu250" or current["memory"] != {"m_axi_0": "DDR[0]"}:
            raise ValueError("Unexpected target")
        if manifest is not None and current != manifest:
            raise ValueError("Deployment manifests differ")
        manifest = current
        booking, node, bdf = (results / "run.txt").read_text().split()
        if (booking, node) != ("101023", "hacc-legacy-01"):
            raise ValueError("Unexpected booking or node")
        samples = list(suite.capture(run / "ila/single.csv", suite.COLUMNS))
        prior.verify_vcd(run / "ila/single.vcd", samples)
        decoded = json.loads((run / "decoded.json").read_text())
        rebuilt = suite.summarize(samples, host, tuple(decoded["period_ns"][k] for k in ("A", "C")))
        if rebuilt != decoded or rebuilt["counts"]["A"] != rebuilt["counts"]["C"]:
            raise ValueError("Archived decode does not reproduce")
        counts = rebuilt["counts"]["A"]
        if counts["ar"] != int(host["logical_reads"]) or counts["aw"] != int(host["logical_writes"]):
            raise ValueError("AXI transaction counts differ from the host")
        for event in decoded["A"]:
            if event["channel"] in ("r", "b") and event[event["channel"] + "resp"] != 0:
                raise ValueError("AXI response error")
        a_tx, c_tx = prior.serial(decoded["A"], "sample"), prior.serial(decoded["C"], "cycle")
        if [x[0] for x in a_tx] != [x[0] for x in c_tx]:
            raise ValueError("Transaction ordering differs")
        requests = [event for event in decoded["A"] if event["channel"] in ("ar", "aw")]
        strobes = iter(event["wstrb"] for event in decoded["A"] if event["channel"] == "w")
        paired = anchors(samples, decoded)
        ratios = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(paired, paired[1:])]
        if any(value != 3 for value in ratios):
            raise ValueError("Observed clocks do not support the nominal 1:3 ratio")
        timing = {row["corner"]: float(row["datapath_ns"])
                  for row in prior.rows(results / "marker-path.tsv", "\t")}
        lo, hi = offset_interval(paired, A_PERIOD, C_PERIOD, timing["min"], timing["max"])
        if lo > hi:
            raise ValueError("Markers disagree with the observation-delay model")
        routed_lo, routed_hi = offset_interval(paired, decoded["period_ns"]["A"],
                                               decoded["period_ns"]["C"], timing["min"], timing["max"])
        clocks.append(dict(mode=mode, marker_pairs=paired, native_ratio=ratios,
                           marker_path_ns=timing, offset_min_ns=lo, offset_max_ns=hi,
                           routed_period_offset_min_ns=routed_lo,
                           routed_period_offset_max_ns=routed_hi,
                           routed_periods_consistent=routed_lo <= routed_hi))
        per_kind = {"read": 0, "write": 0}
        for index, (at, ct, request) in enumerate(zip(a_tx, c_tx, requests), 1):
            kind, ar, aw, az = at
            _, cr, cw, cz = ct
            if request[request["channel"] + "len"] != 0:
                raise ValueError("Unsupported burst")
            per_kind[kind] += 1
            base = dict(mode=mode, kind=kind, index=per_kind[kind])
            la = (az - max(ar, aw)) * A_PERIOD
            lc = (cz - max(cr, cw)) * C_PERIOD
            transactions.append(dict(**base, a_addr=hex(request[request["channel"] + "addr"]),
                                     a_wstrb=format(next(strobes) if kind == "write" else 0, "x"),
                                     a_req=ar, a_data=aw, a_resp=az, c_req=cr, c_data=cw, c_resp=cz,
                                     L_A_ns=la, L_C_ns=lc, residual_ns=la - lc))
            channels = (("AR", ar, cr),) if kind == "read" else (("AW", ar, cr), ("W", aw, cw))
            for channel, aa, cc in channels:
                f = cc * C_PERIOD - aa * A_PERIOD
                ret = az * A_PERIOD - cz * C_PERIOD
                direction.append(dict(**base, request_channel=channel, forward_min_ns=f + lo,
                                      forward_max_ns=f + hi, return_min_ns=ret - hi,
                                      return_max_ns=ret - lo))
        keys = ("words", "operations", "stride_words", "seed", "logical_reads",
                "logical_writes", "buffer_address")
        cases[mode] = "\t".join(map(str, (mode, suite.MODES.index(mode), *(host[k] for k in keys), 1)))
        hardware.append(dict(mode=mode, core_cycles=host["core_cycles"],
                             drain_cycles=host["drain_cycles"], checksum=host["checksum"],
                             reads=host["logical_reads"], writes=host["logical_writes"],
                             run=results.parent.name, bdf=bdf))
    if set(cases) != set(suite.MODES):
        raise ValueError("Incomplete seven-mode matrix")
    evidence = HERE / "evidence"
    evidence.mkdir(exist_ok=True)
    for name, records in (("hardware.tsv", hardware), ("hardware-transactions.tsv", transactions),
                          ("directional-latencies.tsv", direction)):
        prior.write(evidence / name, records)
    (evidence / "marker-alignment.json").write_text(json.dumps(clocks, indent=2) + "\n")
    (HERE / "u250-ddr/suite.cases").write_text("\n".join(cases[mode] for mode in suite.MODES) + "\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path,
                        default=REPO / ".fpga/hacc-results/booking-101023/u250-ddr")
    args = parser.parse_args()
    analyze(args.capture)
    print("Seven raw captures qualified; native marker ratio 1:3")


if __name__ == "__main__":
    main()
