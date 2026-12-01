"""Measure isolated AXI transport between accelerator tap A and controller tap C.

Run from the repository root:
    python3 -m validation.transport --a a.jsonl --c c.jsonl --timebase timebase.json

Both traces use the handshake JSONL accepted by validation.axi_monitor.
Include an edge row for every cycle of a VALID-without-READY stretch, with
the channel name in "stalls". Outside stretches, idle cycles may be omitted.
The timebase JSON requires a capture window identifier, plus a clock period and
bus width per tap. Add both origins, an alignment identifier and uncertainty in
ps for directional estimates:

    {"window_id":"run-1", "alignment_id":"known-delay-check-1",
     "uncertainty_ps":"500", "c_to_a_offset_bytes":0,
     "a":{"period_ps":"10000","origin_ps":"0","data_bytes":4},
     "c":{"period_ps":"20000/9","origin_ps":"0","data_bytes":32}}

Origins refer to local cycle zero on a common reference. The local round trip
uses only the clock periods and transaction boundaries. Use --local-only to
ignore directional alignment. For repeated addresses, confirm --same-launch
and supply the expected transaction counts from that isolated host launch. The analyzer
uses the stated alignment and reports diagnostic estimates, never calibration
XML. It accepts one-to-one single-beat transactions and an affine byte-address
translation. Wider C reads can cover the A interval. Writes must cover the same
enabled bytes at both taps. Multiple segments or outstanding transactions
require a different pairing strategy and are rejected here.
"""

import argparse
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
import json
from pathlib import Path
from statistics import median
from typing import Optional

from validation.axi_monitor import AXIMonitor


CHANNELS = ("ar", "r", "aw", "w", "b")


@dataclass(frozen=True)
class Clock:
    period_ps: Fraction
    origin_ps: Optional[Fraction]
    data_bytes: int

    @classmethod
    def from_config(cls, config, aligned=True):
        origin = Fraction(config["origin_ps"]) if aligned else None
        clock = cls(Fraction(config["period_ps"]), origin, config["data_bytes"])
        width = clock.data_bytes
        if type(width) is not int or not 1 <= width <= 128 or width & (width - 1):
            raise ValueError("data_bytes must be a power of two between 1 and 128")
        if clock.period_ps <= 0:
            raise ValueError("Clock period must be positive")
        return clock

    def time(self, cycle):
        return self.origin_ps + cycle * self.period_ps


@dataclass(frozen=True)
class Edge:
    valid: int
    accepted: int
    payload: dict


@dataclass(frozen=True)
class Transaction:
    kind: str
    request: Edge
    response: Edge
    data: Optional[Edge] = None

    def events(self):
        return (self.request, self.response) if self.data is None else (
            self.request, self.data, self.response
        )

    def first_cycle(self):
        return min(edge.valid for edge in self.events())


def extract(rows, clock):
    monitor = AXIMonitor(clock.data_bytes)
    channels = {name: [] for name in CHANNELS}
    stalled_since = {}

    for row in rows:
        cycle = row["cycle"]
        stalled = row.get("stalls", [])
        if type(cycle) is not int or cycle < 0:
            raise ValueError("Trace cycle must be a nonnegative integer")
        if not isinstance(stalled, list) or any(ch not in channels for ch in stalled):
            raise ValueError("Invalid stalls list")
        if len(set(stalled)) != len(stalled) or any(ch in row for ch in stalled):
            raise ValueError("Each channel can have only one state per edge")
        if stalled_since and cycle != monitor.previous + 1:
            raise ValueError("Gap inside a VALID-without-READY stretch")

        for ch in CHANNELS:
            if ch not in row:
                continue
            payload = row[ch]
            required = {
                "ar": ("id", "addr", "len", "size"),
                "aw": ("id", "addr", "len", "size"),
                "r": ("id", "last", "resp"),
                "w": ("last", "strb"),
                "b": ("id", "resp"),
            }[ch]
            if any(key not in payload or type(payload[key]) not in (int, bool)
                   for key in required):
                raise ValueError(f"Missing or invalid {ch} payload fields")
            if ch in ("ar", "aw") and (payload["addr"] < 0 or payload["len"] != 0):
                raise ValueError("Expected nonnegative addresses and single-beat requests")
            if ch in ("r", "b") and not 0 <= payload["resp"] <= 3:
                raise ValueError("Invalid AXI response code")
            channels[ch].append(Edge(stalled_since.get(ch, cycle), cycle, payload))

        monitor.feed(row)
        stalled_since = {ch: stalled_since.get(ch, cycle) for ch in stalled}

    protocol = monitor.finish()
    transactions = [
        Transaction("read", request, response)
        for request, response in zip(channels["ar"], channels["r"])
    ] + [
        Transaction("write", request, response, data)
        for request, data, response in zip(
            channels["aw"], channels["w"], channels["b"]
        )
    ]
    transactions.sort(key=Transaction.first_cycle)
    last = -1
    for tx in transactions:
        if tx.first_cycle() <= last:
            raise ValueError("Overlapping or ambiguous transactions at one tap. Use an isolated "
                             "single-outstanding launch; use per-tap analysis for concurrent read4 traffic")
        if tx.response.valid < max(e.accepted for e in tx.events()[:-1]):
            raise ValueError("Response VALID predates acceptance of its request")
        if tx.response.payload["id"] != tx.request.payload["id"]:
            raise ValueError("Ambiguous response order")
        last = tx.response.accepted
    return transactions, protocol["counts"]


def touched_interval(tx, offset):
    addr = tx.request.payload["addr"]
    size = 1 << tx.request.payload["size"]
    return addr + offset, addr - addr % size + size + offset


def enabled_bytes(tx, width, offset):
    address = tx.request.payload["addr"]
    base = address - address % width + offset
    mask = tx.data.payload["strb"]
    return {base + lane for lane in range(width) if (mask >> lane) & 1}


def measure_pair(a, c, a_clock, c_clock, offset, uncertainty_ps, index):
    if a.kind != c.kind:
        raise ValueError(f"Pair {index}: transaction directions differ")
    a_start, a_end = touched_interval(a, 0)
    c_start, c_end = touched_interval(c, offset)
    delays = {}
    if a.kind == "read":
        if not c_start <= a_start < a_end <= c_end:
            raise ValueError(f"Pair {index}: C read does not cover the A byte interval")
        if uncertainty_ps is not None:
            delays = {
                "read_forward": c_clock.time(c.request.accepted) - a_clock.time(a.request.accepted),
                "read_return": a_clock.time(a.response.valid) - c_clock.time(c.response.valid),
            }
    else:
        a_bytes = enabled_bytes(a, a_clock.data_bytes, 0)
        c_bytes = enabled_bytes(c, c_clock.data_bytes, offset)
        if not a_bytes or a_bytes != c_bytes:
            raise ValueError(f"Pair {index}: write byte masks differ or are empty")
        if uncertainty_ps is not None:
            delays = {
                "aw_forward": c_clock.time(c.request.accepted) - a_clock.time(a.request.accepted),
                "w_forward": c_clock.time(c.data.accepted) - a_clock.time(a.data.accepted),
                "write_return": a_clock.time(a.response.valid) - c_clock.time(c.response.valid),
            }

    def local_cycles(tx):
        # A write is fully accepted when AW and its single W beat have both arrived.
        return tx.response.valid - max(edge.accepted for edge in tx.events()[:-1])

    a_service, c_service = local_cycles(a), local_cycles(c)
    a_ps, c_ps = a_service * a_clock.period_ps, c_service * c_clock.period_ps
    round_trip_ps = a_ps - c_ps
    directional_reasons = []
    for name, delay in delays.items():
        if delay < -uncertainty_ps:
            raise ValueError(f"Pair {index}: negative {name} outside timebase uncertainty; "
                             "use --local-only to analyze local intervals")
    if any(delay < 0 for delay in delays.values()):
        directional_reasons.append("negative_within_alignment_uncertainty")
    reasons = []
    if any(edge.valid != edge.accepted for edge in (*a.events(), *c.events())):
        reasons.append("backpressure")
    if a.response.payload["resp"] != 0 or c.response.payload["resp"] != 0:
        reasons.append("non_okay_response")

    def timestamps(tx):
        names = ("request", "response") if tx.data is None else ("request", "data", "response")
        return {
            name: {"valid": edge.valid, "accepted": edge.accepted}
            for name, edge in zip(names, tx.events())
        }

    sample = {
        "pair": index,
        "kind": a.kind,
        "a_byte_interval": [a_start, a_end],
        "c_byte_interval_in_a": [c_start, c_end],
        "a_cycles": timestamps(a),
        "c_cycles": timestamps(c),
        "delays_ns": {name: float(ps / 1000) for name, ps in delays.items()},
        "round_trip": {
            "a_cycles": a_service, "c_cycles": c_service,
            "a_ns": float(a_ps / 1000), "c_ns": float(c_ps / 1000),
            "interconnect_ns": float(round_trip_ps / 1000),
            "interconnect_a_cycles": float(round_trip_ps / a_clock.period_ps),
            "interconnect_c_cycles": float(round_trip_ps / c_clock.period_ps),
            "excluded": reasons,
        },
        "excluded": directional_reasons + reasons,
    }
    return sample, delays, round_trip_ps


def summarize(delays_ps):
    values = sorted(Fraction(ps, 1000) for ps in delays_ps)
    n = len(values)
    result = dict.fromkeys(("min", "max", "mean", "p05", "p50", "p95", "p99"))
    if n:
        result.update(min=float(values[0]), max=float(values[-1]),
                      mean=float(sum(values) / n), p50=float(median(values)))
        for percentile in (5, 95, 99):
            result[f"p{percentile:02}"] = float(values[(percentile * n + 99) // 100 - 1])
    return {"count": n, **result}


def analyze_transport(a_rows, c_rows, config, *, local_only=False, same_launch=False,
                      expect_reads=None, expect_writes=None):
    if not isinstance(config.get("window_id"), str) or not config["window_id"].strip():
        raise ValueError("An explicit window_id is required")
    alignment_fields = (
        "alignment_id" in config, "uncertainty_ps" in config,
        "origin_ps" in config["a"], "origin_ps" in config["c"],
    )
    aligned = not local_only and any(alignment_fields)
    if aligned and (not all(alignment_fields) or
                    not isinstance(config["alignment_id"], str) or not config["alignment_id"].strip()):
        raise ValueError("Directional estimates require alignment_id, uncertainty_ps and both origins")
    uncertainty = Fraction(config["uncertainty_ps"]) if aligned else None
    c_offset = config.get("c_to_a_offset_bytes", 0)
    if (uncertainty is not None and uncertainty < 0) or type(c_offset) is not int:
        raise ValueError("Invalid timebase uncertainty or byte-address offset")

    a_clock, c_clock = (Clock.from_config(config[tap], aligned) for tap in ("a", "c"))
    a, a_counts = extract(a_rows, a_clock)
    c, c_counts = extract(c_rows, c_clock)
    if len(a) != len(c):
        raise ValueError(f"Trace counts differ: A has {len(a)} and C has {len(c)}")
    if not a:
        raise ValueError("No complete A/C transactions")

    expected = {"read": expect_reads, "write": expect_writes}
    for kind, count in expected.items():
        if count is not None and (type(count) is not int or count < 0 or
                                  any(sum(tx.kind == kind for tx in trace) != count for trace in (a, c))):
            raise ValueError(f"Expected {count} complete {kind} transactions in both tap windows")
    repeated = {kind for trace in (a, c) for (kind, _), count in
                Counter((tx.kind, tx.request.payload["addr"]) for tx in trace).items() if count > 1}
    if repeated and (not same_launch or any(expected[kind] is None for kind in repeated)):
        raise ValueError("Repeated addresses require --same-launch and the expected read/write "
                         "counts from one complete isolated launch; ordinal pairing alone is ambiguous")

    round_trips = {"read": [], "write": []}
    kept = {name: [] for name in (
        "read_forward", "read_return", "aw_forward", "w_forward", "write_return"
    )}
    samples = []
    exclusions = Counter()
    for index, (a_tx, c_tx) in enumerate(zip(a, c)):
        sample, delays, round_trip = measure_pair(a_tx, c_tx, a_clock, c_clock, c_offset, uncertainty, index)
        samples.append(sample)
        if not sample["round_trip"]["excluded"]:
            round_trips[a_tx.kind].append(round_trip)
        exclusions.update(sample["excluded"])
        if not sample["excluded"]:
            for name, value in delays.items():
                kept[name].append(value)

    metrics = {name: summarize(values) for name, values in kept.items()}
    estimates = {name: metrics[name]["p50"] for name in (
        "read_forward", "read_return", "write_return"
    )}
    estimates["write_forward"] = (
        max(metrics[name]["p50"] for name in ("aw_forward", "w_forward"))
        if kept["aw_forward"] else None
    )
    return {
        "status": "diagnostic",
        "timebase": config,
        "directional_alignment_used": aligned,
        "pairing": {"same_launch_confirmed": same_launch, "expected_counts": expected},
        "round_trip_ns": {kind: summarize(values) for kind, values in round_trips.items()},
        "nominal_estimates_ns": estimates,
        "metrics_ns": metrics,
        "protocol_counts": {"a": a_counts, "c": c_counts},
        "exclusion_counts": dict(exclusions),
        "samples": samples,
    }


def read_events(path):
    with path.open() as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for option in ("a", "c", "timebase"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    parser.add_argument("--local-only", action="store_true", help="Ignore directional alignment metadata")
    parser.add_argument("--same-launch", action="store_true", help="Confirm both complete windows are from one isolated host launch")
    parser.add_argument("--expect-reads", type=int, help="Expected complete read transactions at each tap")
    parser.add_argument("--expect-writes", type=int, help="Expected complete write transactions at each tap")
    args = parser.parse_args()
    try:
        result = analyze_transport(
            read_events(args.a), read_events(args.c), json.loads(args.timebase.read_text()),
            local_only=args.local_only, same_launch=args.same_launch,
            expect_reads=args.expect_reads, expect_writes=args.expect_writes,
        )
    except (OSError, TypeError, ValueError, KeyError, ZeroDivisionError) as exc:
        parser.exit(2, f"AXI transport analysis failed: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
