#!/usr/bin/env python3
"""Qualify the raw captures and extract observed serial AXI intervals."""
import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from fpga.calibration.benchmark.ila_single import suite_trace as suite


def rows(path, delimiter=","):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def write(path, records):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), delimiter="\t")
        writer.writeheader()
        writer.writerows(records)


def verify_vcd(path, samples):
    names, values, changes = {}, {}, {}
    stamp = None
    with path.open() as stream:
        for line in stream:
            line = line.strip()
            if line.startswith("$var "):
                _, _, _, code, signal, *_ = line.split()
                signal = signal.rsplit("/", 1)[-1]
                if signal in suite.COLUMNS:
                    names[code] = signal
            elif line.startswith("#"):
                stamp = int(line[1:])
            elif stamp is not None and line and line[0] in "01b":
                value, code = line[1:].split() if line[0] == "b" else (line[0], line[1:])
                if code in names:
                    changes.setdefault(stamp, {})[names[code]] = int(value, 2)
    if set(names.values()) != set(suite.COLUMNS) or any(t >= len(samples) for t in changes):
        raise ValueError(f"{path}: unexpected sample encoding")
    for index, sample in enumerate(samples):
        values.update(changes.get(index, {}))
        if tuple(values.get(key) for key in suite.COLUMNS) != sample:
            raise ValueError(f"{path}: VCD and CSV differ at sample {index}")


def serial(events, time):
    current = {}
    transactions = []
    end = -1
    for event in events:
        channel, at = event["channel"], event[time]
        if channel in current or at <= end:
            raise ValueError("Overlapping transactions or multiple beats")
        current[channel] = event
        if channel not in ("r", "b"):
            continue
        write_access = channel == "b"
        expected = {"aw", "w", "b"} if write_access else {"ar", "r"}
        if current.keys() != expected or not current["w" if write_access else "r"].get(
                "wlast" if write_access else "rlast"):
            raise ValueError("Incomplete or nonserial transaction")
        if write_access:
            start, data = current["aw"][time], current["w"][time]
        else:
            start = data = current["ar"][time]
        if min(start, data) <= end or max(start, data) >= at:
            raise ValueError("Inconsistent handshake ordering")
        transactions.append(("write" if write_access else "read", start, data, at))
        current = {}
        end = at
    if current:
        raise ValueError("Unfinished AXI transaction")
    return transactions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, default=REPO / ".fpga/hacc-results/booking-100939")
    parser.add_argument("--output", type=Path, default=HERE)
    args = parser.parse_args()
    evidence = args.output / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    summary, transactions = [], []
    for target in json.loads((HERE / "models.json").read_text()):
        source = args.capture / target / "results"
        periods = {row["tap"]: float(row["period_ns"]) for row in rows(source / "clock-periods.tsv", "\t")}
        target_dir = args.output / target
        target_dir.mkdir(exist_ok=True)
        cases = []
        for ordinal, mode in enumerate(suite.MODES):
            run = source / mode
            host, = rows(run / f"{mode}.csv")
            samples = list(suite.capture(run / "ila/single.csv", suite.COLUMNS))
            verify_vcd(run / "ila/single.vcd", samples)
            if (len(samples) != suite.SAMPLE_COUNT
                    or [i for i, row in enumerate(samples) if row[1]] != [suite.TRIGGER_POSITION]
                    or (host["status"], host["mode"]) != ("pass", mode)):
                raise ValueError(f"{target}/{mode}: unexpected window, trigger or host status")
            a, drain_sample = suite.accelerator(samples)
            a_counts = suite.check_counts(a, host)
            if (a_counts["ar"] != int(host["logical_reads"])
                    or a_counts["aw"] != int(host["logical_writes"])
                    or drain_sample - suite.TRIGGER_POSITION != int(host["drain_cycles"]) + 1):
                raise ValueError(f"{target}/{mode}: tap A differs from host counts or drain time")
            invalid = sum(row[6] for row in samples)
            c = []
            if not invalid:
                result = suite.summarize(samples, host, (periods["A"], 20 / 9))
                if result != json.loads((run / "decoded.json").read_text()):
                    raise ValueError(f"{target}/{mode}: archived controller decode differs")
                c = serial(result["C"], "cycle")
            a_tx = serial(a, "sample")
            requests = [event for event in a if event["channel"] in ("ar", "aw")]
            strobes = iter(event["wstrb"] for event in a if event["channel"] == "w")
            if c and [tx[0] for tx in a_tx] != [tx[0] for tx in c]:
                raise ValueError(f"{target}/{mode}: transaction order differs between taps")
            summary.append(dict(target=target, **host, a_period_ns=periods["A"],
                                c_period_routed_ns=periods["C"], invalid_samples=invalid,
                                first_invalid_sample=next((i for i, row in enumerate(samples) if row[6]), ""),
                                c_frames=sum(row[3] for row in samples), c_qualified=bool(c)))
            for index, (kind, ar, aw, ab) in enumerate(a_tx, 1):
                cr, cw, cb = c[index - 1][1:] if c else ("", "", "")
                la = (ab - max(ar, aw)) * periods["A"]
                lc = (cb - max(cr, cw)) * 20 / 9 if c else None
                request = requests[index - 1]
                channel = request["channel"]
                if request[channel + "len"]:
                    raise ValueError(f"{target}/{mode}: unexpected burst")
                address = request[channel + "addr"]
                strobe = next(strobes) if kind == "write" else 0
                transactions.append(dict(target=target, mode=mode, index=index, kind=kind,
                                         a_addr=hex(address), a_wstrb=format(strobe, "x"),
                                         a_req=ar, a_data=aw, a_resp=ab, c_req=cr, c_data=cw, c_resp=cb,
                                         a_latency_ns=round(la, 6), c_latency_ns=round(lc, 6) if c else "",
                                         residual_ns=round(la - lc, 6) if c else ""))
            keys = ("words", "operations", "stride_words", "seed", "logical_reads", "logical_writes",
                    "buffer_address")
            cases.append("\t".join(map(str, (mode, ordinal, *(host[key] for key in keys), 1))))
        (target_dir / "suite.cases").write_text("\n".join(cases) + "\n")
    write(evidence / "hardware.tsv", summary)
    write(evidence / "hardware-transactions.tsv", transactions)
    print(f"{len(summary)} VCD/CSV pairs verified; {len(transactions)} AXI transactions at A")


if __name__ == "__main__":
    main()
