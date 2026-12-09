"""Decode native tap timestamps from the U55C single-ILA repeat capture."""
import argparse
import json
import math
from pathlib import Path

if __package__:
    from .decode import capture, check_host
else:
    from decode import capture, check_host

COLUMNS = ("ramcal_single_axi", "ramcal_single_trigger", "ramcal_c_marker", "ramcal_c_frame",
           "ramcal_c_data0", "ramcal_c_data1", "ramcal_c_invalid")
TRIGGER_POSITION = 384
MARKER_PERIOD = 255
WORD_SYMBOLS = 10
COUNTER_MASK = 0xFFFF


def decode(samples):
    a_ar, a_r, c_ar, c_r, launches, anchors = [], [], [], [], [], []
    previous_marker = None
    for i, (axi, trigger, marker, frame, data0, data1, invalid) in enumerate(samples):
        if not 0 <= axi < 128 or any(bit not in (0, 1)
                                     for bit in (trigger, marker, frame, data0, data1, invalid)):
            raise ValueError(f"Invalid probe value at sample {i}")
        last, ready, valid, arready, arvalid, write, resetn = ((axi >> bit) & 1 for bit in range(7))
        if invalid or write or not resetn or (valid and not (ready and last)):
            raise ValueError(f"Unsupported transaction, reset or controller error at sample {i}")
        if trigger != (arready & arvalid):
            raise ValueError(f"Accepted AR and trigger probes disagree at sample {i}")
        if trigger:
            a_ar.append(i)
        if valid:
            a_r.append(i)
        if previous_marker is not None and marker != previous_marker:
            # The captured level changes on the sample after the launch edge.
            launches.append((i - 1, marker))
        previous_marker = marker
    if any(right[0] - left[0] != MARKER_PERIOD for left, right in zip(launches, launches[1:])):
        raise ValueError("A marker launch period does not match the instrument")

    cycle = None
    next_frame = 0
    for i, sample in enumerate(samples[:len(samples) - WORD_SYMBOLS + 1]):
        if not sample[3]:
            continue
        if i < next_frame:
            raise ValueError("Overlapping timestamp frames")
        next_frame = i + WORD_SYMBOLS
        data = sum((x[4] | (x[5] << 1)) << (2 * j)
                   for j, x in enumerate(samples[i:next_frame]))
        raw_cycle = data & COUNTER_MASK
        step = None if cycle is None else (raw_cycle - cycle) & COUNTER_MASK
        if step is not None and not 0 < step < 8192:
            raise ValueError("Timestamp frames did not arrive in native cycle order")
        cycle = raw_cycle if step is None else cycle + step
        ar, r, mark, level = ((data >> bit) & 1 for bit in range(16, 20))
        if (ar and r) or not (ar or r or mark):
            raise ValueError("Invalid timestamp frame")
        if ar:
            c_ar.append(cycle)
        if r:
            c_r.append(cycle)
        if mark:
            prior = next((launch for launch in reversed(launches) if launch[0] < i), None)
            if prior is None:
                continue  # Marker launched before the capture buffer.
            if prior[1] != level or (anchors and prior[0] <= anchors[-1][0]):
                raise ValueError("Controller marker cannot be paired with its A launch")
            anchors.append((prior[0], cycle - 2))
    if len(samples) != 1024 or any(len(events) != 4 for events in (a_ar, a_r, c_ar, c_r)):
        raise ValueError("Expected 1024 samples and four events on each AXI handshake")
    if a_ar[0] != TRIGGER_POSITION:
        raise ValueError("Unexpected trigger position")
    if len(anchors) < 2 or anchors[0][1] > c_ar[0] or anchors[-1][1] < c_r[-1]:
        raise ValueError("Need paired markers bracketing the controller transactions")
    reads = list(zip(a_ar, a_r, c_ar, c_r))
    for j, (aa, az, ca, cz) in enumerate(reads):
        if not (aa < az and ca < cz) or (j and (aa <= reads[j - 1][1] or ca <= reads[j - 1][3])):
            raise ValueError("Unexpected ordering or overlapping reads")
    return reads, anchors


def summarize(samples, periods, delay=None):
    a_period, c_period = periods
    if any(not math.isfinite(x) or x <= 0 for x in periods):
        raise ValueError("Clock periods must be finite and positive")
    reads, anchors = decode(samples)
    if delay is not None:
        lo, hi = delay
        if not (math.isfinite(lo) and math.isfinite(hi) and 0 <= lo <= hi):
            raise ValueError("Invalid marker observation interval")
        offsets = [a * a_period - c * c_period for a, c in anchors]
        offset_lo = max(x + lo for x in offsets)
        offset_hi = min(x + hi for x in offsets)
        if offset_lo > offset_hi:
            raise ValueError("Marker observations disagree with the supplied periods and delay bound")
    report = []
    for aa, az, ca, cz in reads:
        row = dict(A_AR_sample=aa, A_R_sample=az, C_AR_cycle=ca, C_R_cycle=cz)
        row["round_trip_transport_ns"] = (az - aa) * a_period - (cz - ca) * c_period
        if delay is not None:
            request = [ca * c_period + x - aa * a_period for x in (offset_lo, offset_hi)]
            response = [az * a_period - cz * c_period - x for x in (offset_hi, offset_lo)]
            if min(request[1], response[1]) < 0:
                raise ValueError("Clock mapping implies reversed AXI handshakes")
            row["a_to_c_ns"], row["c_to_a_ns"] = request, response
            row["a_to_c_a_cycles"] = [x / a_period for x in request]
            row["c_to_a_a_cycles"] = [x / a_period for x in response]
        report.append(row)
    return {
        "period_ns": dict(A=a_period, C=c_period),
        "marker_observation_bound_ns": delay,
        "markers": [dict(A_launch_sample=a, C_first_sync_cycle=c) for a, c in anchors],
        "transactions": report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_csv", type=Path)
    parser.add_argument("host_csv", type=Path)
    parser.add_argument("--period-ns", nargs=2, type=float, default=(10.0, 20.0 / 9.0),
                        metavar=("A", "C"), help="clock periods, nominal by default")
    parser.add_argument("--marker-delay-ns", nargs=2, type=float, metavar=("MIN", "MAX"),
                        help="full A launch to C first sample interval, including phase wait and uncertainty")
    args = parser.parse_args()
    check_host(args.host_csv)
    print(json.dumps(summarize(list(capture(args.capture_csv, COLUMNS)), args.period_ns,
                               args.marker_delay_ns), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
