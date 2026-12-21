"""Verify a short suite capture and list the accepted AXI events on both taps."""
import argparse
import csv
import json
import re
from pathlib import Path

if __package__:
    from . import probes
else:
    import probes


COLUMNS = ("ramcal_suite_axi", "ramcal_single_trigger", "ramcal_c_marker", "ramcal_c_frame",
           "ramcal_c_data0", "ramcal_c_data1", "ramcal_c_invalid")
CHANNELS = probes.CHANNELS
SAMPLE_COUNT = 2048
TRIGGER_POSITION = 384
FRAME_SYMBOLS = 13
MODES = ("repeat", "chase", "stride", "word-write", "byte-write", "mixed", "read4")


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


def accelerator(samples):
    fields = probes.suite_a_fields()
    events = []
    drained_at = None
    for i, (word, *_) in enumerate(samples[TRIGGER_POSITION:], TRIGGER_POSITION):
        state = {}
        for field, width in fields:
            state[field] = word & ((1 << width) - 1)
            word >>= width
        if word or not state["resetn"]:
            raise ValueError(f"Bad accelerator state or reset at sample {i}")
        if state["drain_done"] and drained_at is None:
            drained_at = i
        for channel in CHANNELS:
            if not (state[channel + "valid"] and state[channel + "ready"]):
                continue
            names = tuple(name for name in state if name.startswith(channel) and
                          not name.endswith(("valid", "ready")))
            events.append(dict(sample=i, channel=channel, **{name: state[name] for name in names}))
    if drained_at is None:
        raise ValueError("Benchmark drain was outside the capture window")
    if events and events[-1]["sample"] >= drained_at:
        raise ValueError("AXI traffic continued after the reported drain")
    return events, drained_at


def controller(samples):
    cycle = None
    end = 0
    markers = []
    events = []
    for i, row in enumerate(samples):
        if not row[3]:
            continue
        end_of_frame = i + FRAME_SYMBOLS
        if i < end:
            raise ValueError("Overlapping controller frames")
        if end_of_frame > len(samples):
            # A periodic marker may start in the last few samples.
            break
        end = end_of_frame
        data = sum((x[4] | (x[5] << 1)) << (2 * j)
                   for j, x in enumerate(samples[i:end]))
        raw_cycle = data & 0xFFFF
        flags = (data >> 16) & 31
        if data >> 25 or not (flags or data & (1 << 23)):
            raise ValueError("Invalid controller frame")
        if cycle is None:
            cycle = raw_cycle
        else:
            difference = (raw_cycle - cycle) & 0xFFFF
            if not 0 < difference < 8192:
                raise ValueError("Controller timestamps are out of order or a marker is missing")
            cycle += difference
        for bit, channel in enumerate(CHANNELS):
            if flags & (1 << bit):
                event = dict(cycle=cycle, channel=channel)
                if channel in ("r", "w"):
                    event[channel + "last"] = (data >> (21 if channel == "r" else 22)) & 1
                events.append(event)
        if data & (1 << 23):
            markers.append(dict(first_sync_cycle=cycle - 2, level=(data >> 24) & 1))
    if not markers or (events and markers[-1]["first_sync_cycle"] <= events[-1]["cycle"]):
        raise ValueError("Missing controller marker after the last captured transaction")
    return events, markers


def check_counts(events, host):
    counts = {channel: sum(entry["channel"] == channel for entry in events)
              for channel in CHANNELS}
    rlast = sum(entry.get("rlast", 0) for entry in events)
    wlast = sum(entry.get("wlast", 0) for entry in events)
    if counts["ar"] != rlast or counts["aw"] != wlast or counts["aw"] != counts["b"]:
        raise ValueError(f"Incomplete AXI transactions: {counts}, RLAST={rlast}, WLAST={wlast}")
    if bool(int(host["logical_reads"])) != bool(counts["ar"]) or (
            bool(int(host["logical_writes"])) != bool(counts["aw"])):
        raise ValueError(f"Captured traffic does not match the benchmark mode: {counts}")
    return counts


def summarize(samples, host, periods):
    if len(samples) != SAMPLE_COUNT:
        raise ValueError(f"Expected {SAMPLE_COUNT} ILA samples")
    if [i for i, row in enumerate(samples) if row[1]] != [TRIGGER_POSITION]:
        raise ValueError("Expected one benchmark start at the trigger position")
    if any(any(bit not in (0, 1) for bit in row[1:]) or row[6] for row in samples):
        raise ValueError("Invalid probe bit, controller reset or event FIFO overflow")
    a_events, drained_at = accelerator(samples)
    c_events, markers = controller(samples)
    return {
        "mode": host["mode"],
        "period_ns": dict(zip(("A", "C"), periods)),
        "start_sample": TRIGGER_POSITION,
        "drained_sample": drained_at,
        "core_cycles": int(host["core_cycles"]),
        "drain_cycles": int(host["drain_cycles"]),
        "counts": {"A": check_counts(a_events, host), "C": check_counts(c_events, host)},
        "controller_markers": markers,
        "A": a_events,
        "C": c_events,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_csv", type=Path)
    parser.add_argument("host_csv", type=Path)
    parser.add_argument("mode", choices=MODES)
    parser.add_argument("--period-ns", nargs=2, type=float, required=True)
    args = parser.parse_args()
    with args.host_csv.open(newline="") as stream:
        host = probes.unique(list(csv.DictReader(stream)), "host launch")
    if (host["mode"], host["status"]) != (args.mode, "pass"):
        raise ValueError("Expected a passing host launch for the captured mode")
    print(json.dumps(summarize(list(capture(args.capture_csv, COLUMNS)), host, args.period_ns), indent=2))


if __name__ == "__main__":
    main()
