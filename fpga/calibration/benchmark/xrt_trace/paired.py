"""Decode one isolated accelerator launch from a qualified two-monitor XRT trace."""
import argparse
import csv
from collections import defaultdict
from decimal import Decimal
import json
from pathlib import Path
import re
import sys


DIRECTIONS = ("read", "write")
KERNEL_MONITOR = "fpga_kernel_1/m_axi_0-HBM[0]"
# XRT 2.19.194 VPStaticDatabase uses bit 0 for XMON_TRACE_PROPERTY_MASK.
TRACE_ENABLED = 1


def trace_monitors(layout, resource="HBM[0]"):
    names = [entry["m_name"] for entry in layout["m_debug_ip_data"]
             if entry["m_type"] == "AXI_MM_MONITOR"
             and int(entry["m_properties"]) & TRACE_ENABLED]
    tags = (resource, "bank0") if resource == "DDR[0]" else (resource,)
    bank = "(?:" + "|".join(re.escape(tag) for tag in tags) + ")"
    kernel = [name for name in names
              if re.fullmatch("fpga_kernel_1/m_axi_0-" + bank, name)]
    memory = [name for name in names if name.startswith("memory_subsystem/")
              and re.search(r"(?<!\w)" + bank + r"(?!\w)", name)]
    if len(kernel) != 1 or len(memory) != 1:
        raise ValueError(f"Expected trace-enabled kernel and {resource} monitors. Found: {names}. "
                         "Inspect debug-ip-layout.json before using this link.")
    return {"kernel_monitor": kernel[0], "memory_monitor_candidate": memory[0]}


def intervals(path, monitors):
    buckets = {}
    groups = []
    section = None
    headers = {}
    starts = {}
    transfers = defaultdict(list)
    event_ids = set()
    with path.open(newline="") as stream:
        for row in csv.reader(stream):
            if not row:
                continue
            if len(row) == 1:
                section = row[0]
                continue
            if section == "HEADER":
                headers[row[0]] = row[1]
            elif section == "STRUCTURE":
                if row[0] == "Group_Start":
                    groups.append(row[-1] if len(row) > 2 else "")
                elif row[0] == "Group_End":
                    groups.pop()
                elif row[0] == "Static_Row" and row[2] in ("Read Channel", "Write Channel"):
                    for tap, name in monitors.items():
                        if groups and groups[-1].endswith(" " + name):
                            channel = row[2].split()[0].lower()
                            bucket = int(row[1])
                            if bucket in buckets or (tap, channel) in buckets.values():
                                raise ValueError("Duplicate monitor lane in XRT trace")
                            buckets[bucket] = (tap, channel)
            elif section == "EVENTS":
                event, start, timestamp, bucket, event_type = row[:5]
                lane = buckets.get(int(bucket))
                if lane is None:
                    continue
                event_id = int(event)
                if event_id in event_ids or event_type != "KERNEL_" + lane[1].upper():
                    raise ValueError("Duplicate or unexpected event on an AXI monitor lane")
                event_ids.add(event_id)
                time_ns = Decimal(timestamp) * 1_000_000
                if not time_ns.is_finite():
                    raise ValueError("Invalid XRT timestamp")
                if int(start) == 0:
                    starts[event_id] = (lane, time_ns)
                else:
                    begin = starts.pop(int(start), None)
                    if begin is None or begin[0] != lane or time_ns <= begin[1]:
                        raise ValueError("Missing or invalid matched XRT start")
                    transfers[lane].append((begin[1], time_ns))
    if headers.get("Resolution") != "ms" or headers.get("VTF File Type") != "1":
        raise ValueError("Expected an XRT device timeline with timestamps in milliseconds")
    if len(buckets) != len(DIRECTIONS) * len(monitors) or starts:
        raise ValueError("Missing monitor lanes or incomplete transactions in the XRT trace")
    return transfers


def verified_capture(run, manifest, expected_uuid):
    if expected_uuid.lower() not in (run / "device-after.txt").read_text().lower():
        raise ValueError("Device report does not show the bundle's xclbin UUID")
    log = (run / "host.log").read_text()
    if re.search(r"(?i)(overflow|incomplete|unfinished events|approximate ends|dropped events|trace[^\n]*\bfull\b)", log):
        raise ValueError("The XRT log reports potentially incomplete trace data")
    with (run / "host.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 1 or rows[0]["status"] != "pass":
        raise ValueError("Expected one passing benchmark launch per trace")
    trace, = list(run.glob("device_trace*.csv"))
    profile = manifest["xrt_profile_trace_ac"]
    monitors = {"a": profile["kernel_monitor"], "c": profile["memory_monitor_candidate"]}
    return rows[0], trace, monitors


def qualify(path, manifest, monitors):
    receipt = json.loads(path.read_text())
    expected = {
        "xclbin_uuid": manifest["xclbin"]["xclbin_uuid"],
        "topology_sha256": manifest["xrt_profile_trace_ac"]["topology_sha256"],
        "kernel_monitor": monitors["a"],
        ("memory_ingress_monitor" if manifest["memory"]["m_axi_0"] == "DDR[0]"
         else "hbm_ingress_monitor"): monitors["c"],
    }
    if any(receipt.get(key) != value for key, value in expected.items()):
        raise ValueError("Qualification does not match the routed bundle and A/C monitors")
    if not all(isinstance(receipt.get(key), str) and receipt[key].strip()
               for key in ("topology_evidence", "alignment_evidence", "read_events", "write_events")):
        raise ValueError("Document topology, alignment and the meaning of the XRT event boundaries")
    offset = Decimal(str(receipt["c_to_a_time_offset_ns"]))
    uncertainty = Decimal(str(receipt["uncertainty_ns"]))
    if not offset.is_finite() or not uncertainty.is_finite() or uncertainty <= 0:
        raise ValueError("Expected a finite relative offset and positive uncertainty")
    return offset, uncertainty


def isolated_pairs(transfers, host, offset, uncertainty):
    by_tap = {}
    for tap in ("a", "c"):
        correction = offset if tap == "c" else Decimal(0)
        samples = sorted((start + correction, end + correction, kind)
                         for kind in DIRECTIONS for start, end in transfers[tap, kind])
        if tap == "c":
            # The host preloads before launch and reads back after drain.
            lower = by_tap["a"][0][0] - uncertainty
            upper = by_tap["a"][-1][1] + uncertainty
            samples = [tx for tx in samples if tx[1] >= lower and tx[0] <= upper]
        if not samples or any(prev[1] >= current[0] for prev, current in zip(samples, samples[1:])):
            raise ValueError(f"Expected non-overlapping benchmark transactions at tap {tap.upper()}")
        for kind in DIRECTIONS:
            count = int(host["logical_" + kind + "s"])
            if sum(tx[2] == kind for tx in samples) != count:
                raise ValueError(f"Tap {tap.upper()} {kind} count differs from the passing host CSV")
        by_tap[tap] = samples
    results = []
    for index, (a, c) in enumerate(zip(by_tap["a"], by_tap["c"]), 1):
        a_start, a_end, kind = a
        c_start, c_end, c_kind = c
        forward, backward = c_start - a_start, a_end - c_end
        if kind != c_kind or min(forward, backward) < -uncertainty:
            raise ValueError(f"A/C pair {index} violates kind or timestamp ordering")
        results.append((index, kind, a_start, c_start, c_end, a_end,
                        forward, backward, c_end - c_start, a_end - a_start, uncertainty))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--qualification", type=Path,
                        help="External routed topology and timestamp qualification for this xclbin")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    host, trace, monitors = verified_capture(args.capture, manifest, manifest["xclbin"]["xclbin_uuid"])
    transfers = intervals(trace, monitors)
    if args.qualification is None:
        for tap, name in monitors.items():
            counts = ", ".join(f"{kind}={len(transfers[tap, kind])}" for kind in DIRECTIONS)
            print(f"{tap.upper()} {name}: {counts} XRT intervals before launch-window filtering")
        print("Supply --qualification before calculating directional latency.")
        return
    offset, uncertainty = qualify(args.qualification, manifest, monitors)
    rows = isolated_pairs(transfers, host, offset, uncertainty)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("transaction", "kind", "a_start_ns", "c_start_ns", "c_end_ns",
                     "a_end_ns", "forward_ns", "return_ns", ("ddr_axi_local_ns" if manifest["memory"]["m_axi_0"] == "DDR[0]" else "hbm_axi_local_ns"),
                     "kernel_axi_local_ns", "alignment_uncertainty_ns"))
    writer.writerows(rows)


if __name__ == "__main__":
    main()
