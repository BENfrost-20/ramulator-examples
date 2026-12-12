#!/usr/bin/env python3
"""Bound directional HBM transport with routed marker delay and native timestamps."""
import argparse
import json
import re
from pathlib import Path

from analyze import HERE, REPO, rows, suite, write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, default=REPO / ".fpga/hacc-results/booking-100939")
    args = parser.parse_args()
    transactions = rows(HERE / "evidence/hardware-transactions.tsv", "\t")
    output, evidence = [], []
    for target in ("u55c-hbm", "u280-hbm"):
        source = args.capture / target / "results"
        timing = {row["corner"]: float(row["datapath_ns"])
                  for row in rows(source / "marker-path.tsv", "\t")}
        uncertainties = []
        for corner in ("min", "max"):
            text = (source / f"marker-{corner}.rpt").read_text()
            uncertainties.extend(abs(float(x)) for x in re.findall(
                r"clock uncertainty\s+([-\d.]+)", text))
        if not uncertainties:
            raise ValueError("Missing clock uncertainty")
        uncertainty = max(uncertainties)
        c_period = 20 / 9
        delay = (max(0, timing["min"] - uncertainty),
                 timing["max"] + c_period + uncertainty)
        for mode in suite.MODES:
            capture = list(suite.capture(source / mode / "ila/single.csv", suite.COLUMNS))
            decoded = json.loads((source / mode / "decoded.json").read_text())
            launches = [(i - 1, capture[i][2]) for i in range(1, len(capture))
                        if capture[i][2] != capture[i - 1][2]]
            if any(b[0] - a[0] != 255 for a, b in zip(launches, launches[1:])):
                raise ValueError("Unexpected marker launch period")
            marker_frames = []
            for i, sample in enumerate(capture[:-12]):
                if not sample[3]:
                    continue
                data = sum((x[4] | x[5] << 1) << (2 * j)
                           for j, x in enumerate(capture[i:i + 13]))
                if data & (1 << 23):
                    marker_frames.append((i, (data >> 24) & 1))
            if len(marker_frames) != len(decoded["controller_markers"]):
                raise ValueError("Marker frame count differs")
            anchors = []
            for (frame, level), marker in zip(marker_frames, decoded["controller_markers"]):
                prior = next((launch for launch in reversed(launches) if launch[0] < frame), None)
                if prior is None:
                    continue
                if prior[1] != level or anchors and prior[0] <= anchors[-1][0]:
                    raise ValueError("Ambiguous marker pairing")
                anchors.append((prior[0], marker["first_sync_cycle"]))
            if (len(anchors) < 2 or anchors[0][1] > decoded["C"][0]["cycle"]
                    or anchors[-1][1] < decoded["C"][-1]["cycle"]):
                raise ValueError("Markers must bracket transactions")
            offset_lo = max(a * 10 - c * c_period + delay[0] for a, c in anchors)
            offset_hi = min(a * 10 - c * c_period + delay[1] for a, c in anchors)
            if offset_lo > offset_hi:
                raise ValueError("Inconsistent marker bounds")
            evidence.append(dict(target=target, mode=mode, marker_delay_min_ns=delay[0],
                                 marker_delay_max_ns=delay[1], uncertainty_ns=uncertainty,
                                 offset_min_ns=offset_lo, offset_max_ns=offset_hi,
                                 anchors=anchors))
            for tx in transactions:
                if (tx["target"], tx["mode"]) != (target, mode):
                    continue
                base = dict(target=target, mode=mode, index=tx["index"], kind=tx["kind"])
                channels = (("AR", "a_req", "c_req"),) if tx["kind"] == "read" else (
                    ("AW", "a_req", "c_req"), ("W", "a_data", "c_data"))
                for channel, a_key, c_key in channels:
                    forward = int(tx[c_key]) * c_period - int(tx[a_key]) * 10
                    backward = int(tx["a_resp"]) * 10 - int(tx["c_resp"]) * c_period
                    output.append(dict(**base, request_channel=channel,
                                       forward_min_ns=forward + offset_lo,
                                       forward_max_ns=forward + offset_hi,
                                       return_min_ns=backward - offset_hi,
                                       return_max_ns=backward - offset_lo))
    write(HERE / "evidence/directional-latencies.tsv", output)
    (HERE / "evidence/directional-markers.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"{len(output)} directional HBM intervals")


if __name__ == "__main__":
    main()
