"""Measure directional U55C HBM latency from a qualified single-ILA capture."""
import argparse
import csv
import json
import math
from pathlib import Path
import re
from statistics import mean

if __package__:
    from ..ila import probes
else:
    import probes

COLUMNS = ("ramcal_single_axi", "ramcal_single_trigger",
           "ramcal_c_seen_ar", "ramcal_c_seen_r", "ramcal_c_invalid")
REPEAT = {"mode": "repeat", "operations": "4", "logical_reads": "4", "logical_writes": "0",
          "words": "65536", "stride_words": "0", "seed": "12345", "repetition": "0", "status": "pass"}


def capture(path, columns=COLUMNS):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.reader(stream)
        header = next(reader)
        index = [probes.unique([i for i, value in enumerate(header)
                  if re.search(r"(?:^|/)" + name + r"(?:\[\d+(?::\d+)?\])?$", value.strip())],
                  f"{name} capture column") for name in columns]
        cycle = header.index("Sample in Buffer")
        radices = next(reader)
        if radices[0].split(" - ", 1)[0].strip().lower() != "radix":
            raise ValueError("Expected the Vivado radix row")
        for expected, row in enumerate(reader):
            if int(row[cycle]) != expected:
                raise ValueError("Expected contiguous samples starting at zero")
            yield tuple(probes.number(row[i], radices[i]) for i in index)


def pair_samples(samples):
    events = {name: [] for name in ("A_AR", "A_R", "C_AR_seen", "C_R_seen")}
    triggers = []
    size = 0
    for i, (a, trigger, c_ar, c_r, bad) in enumerate(samples):
        size += 1
        if not 0 <= a < 128 or any(bit not in (0, 1) for bit in (trigger, c_ar, c_r, bad)):
            raise ValueError(f"Invalid probe width at sample {i}")
        last, ready, valid, arready, arvalid, write, resetn = ((a >> bit) & 1 for bit in range(7))
        ar = arready & arvalid
        if not resetn or write or bad or (valid and not (ready and last)):
            raise ValueError(f"Reset, write, stalled/multibeat response or C event error at sample {i}")
        if ar != trigger:
            raise ValueError("Accepted AR and trigger probes disagree")
        if trigger:
            triggers.append(i)
        for channel, active in zip(events, (ar, valid, c_ar, c_r)):
            if active:
                events[channel].append(i)
    counts = {name: len(indices) for name, indices in events.items()}
    if size != 1024 or any(count != 4 for count in counts.values()) or triggers[0] != 16:
        raise ValueError(f"Expected 1024 samples, first trigger at 16 and four events per probe: {counts}")
    reads = []
    for a_ar, a_r, c_ar, c_r in zip(*events.values()):
        if not (a_ar <= c_ar < c_r and a_ar < a_r) or (reads and a_ar <= reads[-1]["A_R"]):
            raise ValueError("Unexpected event ordering or overlapping reads")
        if reads and c_ar <= reads[-1]["C_R_seen"]:
            raise ValueError("Controller notifications overlap across reads")
        reads.append(dict(zip(events, (a_ar, a_r, c_ar, c_r))))
    return counts, reads


def summarize(samples, calibration=None):
    counts, reads = pair_samples(samples)
    request = mean(r["C_AR_seen"] - r["A_AR"] for r in reads)
    response = mean(r["A_R"] - r["C_R_seen"] for r in reads)
    report = {"unit": "100 MHz accelerator cycles", "counts": counts, "transactions": reads,
              "raw_means": {"request": request, "response": response},
              "archived_transport_median_booking_99877": 12.0}
    if calibration is not None:
        def interval(channel):
            lo, hi = calibration[channel]
            if not (math.isfinite(lo) and math.isfinite(hi) and 0 <= lo <= hi):
                raise ValueError(f"Invalid debug-delay bounds for {channel}")
            return lo, hi

        evidence = calibration["evidence"]
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError("Identify the marker evidence or routed timing bound")
        ar_lo, ar_hi = interval("d_AR")
        r_lo, r_hi = interval("d_R")
        req = [request - ar_hi, request - ar_lo]
        rsp = [response + r_lo, response + r_hi]
        if req[1] < 0 or rsp[1] < 0:
            raise ValueError("Calibration implies a negative physical delay")
        total = [req[0] + rsp[0], req[1] + rsp[1]]
        report["debug_delay_calibration"] = calibration
        report["corrected_mean_intervals"] = {"request": req, "response": rsp, "sum": total}
        report["sum_interval_minus_archived_median"] = [bound - 12 for bound in total]
    return report


def check_host(path):
    with path.open(newline="") as stream:
        row = probes.unique(list(csv.DictReader(stream)), "host launch")
    if any(row.get(name) != expected for name, expected in REPEAT.items()):
        raise ValueError("Host must PASS the matched four-read repeat launch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_csv", type=Path)
    parser.add_argument("host_csv", type=Path)
    parser.add_argument("--calibration", type=Path, help="JSON with d_AR, d_R bounds and evidence")
    args = parser.parse_args()
    check_host(args.host_csv)
    calibration = json.loads(args.calibration.read_text()) if args.calibration else None
    print(json.dumps(summarize(capture(args.capture_csv), calibration), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
