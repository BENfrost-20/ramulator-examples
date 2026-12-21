#!/usr/bin/env python3
"""Decode qualified single-ILA acquisitions and compare bounded transport to a profile."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fpga.calibration.benchmark.ila_single import suite_trace as suite


def rows(path):
    with path.open(newline='') as stream:
        return list(csv.DictReader(stream))


def write(path, records):
    if not records:
        raise ValueError('No qualified transactions')
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), delimiter='\t')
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


def alignment(samples, decoded, source, periods):
    """Intersect routed marker bounds; reject ambiguous or unbracketed epochs."""
    with (source / 'marker-path.tsv').open() as stream:
        timing = {r['corner']: float(r['datapath_ns'])
                  for r in csv.DictReader(stream, delimiter='\t')}
    uncertainty = []
    for corner in ('min', 'max'):
        uncertainty.extend(abs(float(v)) for v in re.findall(
            r'clock uncertainty\s+([-\d.]+)',
            (source / ('marker-' + corner + '.rpt')).read_text()))
    if not uncertainty:
        raise ValueError('Missing clock uncertainty')
    delay = (max(0, timing['min'] - max(uncertainty)),
             timing['max'] + periods['C'] + max(uncertainty))
    launches = [(i - 1, samples[i][2]) for i in range(1, len(samples))
                if samples[i][2] != samples[i - 1][2]]
    if any(b[0] - a[0] != 255 for a, b in zip(launches, launches[1:])):
        raise ValueError('Unexpected marker launch period')
    frames = []
    for i, sample in enumerate(samples[:-12]):
        if sample[3]:
            data = sum((x[4] | x[5] << 1) << (2 * j)
                       for j, x in enumerate(samples[i:i + 13]))
            if data & (1 << 23):
                frames.append((i, (data >> 24) & 1))
    if len(frames) != len(decoded['controller_markers']):
        raise ValueError('Marker frame count differs')
    anchors = []
    for (frame, level), marker in zip(frames, decoded['controller_markers']):
        prior = next((v for v in reversed(launches) if v[0] < frame), None)
        if prior is None:
            continue
        if prior[1] != level or anchors and prior[0] <= anchors[-1][0]:
            raise ValueError('Ambiguous marker pairing')
        anchors.append((prior[0], marker['first_sync_cycle']))
    events = decoded['C']
    if (not events or len(anchors) < 2 or anchors[0][1] > events[0]['cycle']
            or anchors[-1][1] < events[-1]['cycle']):
        raise ValueError('Markers must bracket transactions')
    lo = max(a * periods['A'] - c * periods['C'] + delay[0] for a, c in anchors)
    hi = min(a * periods['A'] - c * periods['C'] + delay[1] for a, c in anchors)
    if lo > hi:
        raise ValueError('Inconsistent marker bounds')
    return lo, hi, dict(anchors=anchors, offset_min_ns=lo, offset_max_ns=hi,
                        observation_delay_ns=delay, uncertainty_ns=max(uncertainty))


def extract(run, output, profile, cases=None):
    manifest = json.loads((run / 'manifest.json').read_text())
    memory = manifest['memory']
    if isinstance(memory, dict):
        memory = 'hbm' if set(memory.values()) == {'HBM[0]'} else 'ddr'
    profile = profile or ROOT / 'scripts/profiles' / memory / 'calibration.xml'
    model = ET.parse(str(profile)).getroot()
    configured = {k: float(v) for k, v in model.find('delay_ns').attrib.items()}
    with (run / 'clock-periods.tsv').open() as stream:
        periods = {r['tap']: float(r['period_ns'])
                   for r in csv.DictReader(stream, delimiter='\t')}
    if any(not 0 < periods[k] < 100 for k in ('A', 'C')):
        raise ValueError('Invalid routed periods')
    routed_periods = dict(periods)
    if memory == 'hbm':
        if abs(periods['C'] - 20 / 9) > .01:
            raise ValueError('Unexpected HBM controller period')
        # Match the reference: avoid accumulated rounding of 450 MHz to 2.222 ns.
        periods['C'] = 20 / 9
    selected = cases or manifest.get('selected_cases') or list(suite.MODES)
    if not selected or len(set(selected)) != len(selected) or any(c not in suite.MODES for c in selected):
        raise ValueError('Invalid or duplicate cases')
    transactions, directions, evidence = [], [], []
    for mode in selected:
        folder = run / mode
        host, = rows(folder / (mode + '.csv'))
        if (host['status'], host['mode']) != ('pass', mode):
            raise ValueError('Expected passing host case: ' + mode)
        samples = list(suite.capture(folder / 'ila/single.csv'))
        verify_vcd(folder / 'ila/single.vcd', samples)
        decoded = suite.summarize(samples, host, (periods['A'], periods['C']))
        if any(event[event['channel'] + 'len'] for event in decoded['A']
               if event['channel'] in ('ar', 'aw')):
            raise ValueError('Expected serial single-beat requests')
        if (decoded['counts']['A']['ar'] != int(host['logical_reads']) or
                decoded['counts']['A']['aw'] != int(host['logical_writes']) or
                decoded['drained_sample'] - suite.TRIGGER_POSITION != int(host['drain_cycles']) + 1):
            raise ValueError('Host counts or drain differ from capture')
        a = serial(decoded['A'], 'sample')
        c = serial(decoded['C'], 'cycle')
        if [v[0] for v in a] != [v[0] for v in c]:
            raise ValueError('Transaction order differs between taps')
        lo, hi, anchors = alignment(samples, decoded, run, periods)
        evidence.append(dict(mode=mode, **anchors))
        for index, (at, ct) in enumerate(zip(a, c), 1):
            kind, ar, aw, ab = at
            _, cr, cw, cb = ct
            base = dict(mode=mode, index=index, kind=kind)
            transactions.append(dict(base, a_req=ar, a_data=aw, a_resp=ab,
                c_req=cr, c_data=cw, c_resp=cb,
                L_A_ns=(ab - max(ar, aw)) * periods['A'],
                L_C_ns=(cb - max(cr, cw)) * periods['C'],
                A_AW_to_B_ns=(ab-ar)*periods['A'] if kind == 'write' else '',
                C_AW_to_B_ns=(cb-cr)*periods['C'] if kind == 'write' else '',
                C_W_to_B_ns=(cb-cw)*periods['C'] if kind == 'write' else ''))
            channels = [('AR', ar, cr)] if kind == 'read' else [('AW', ar, cr), ('W', aw, cw)]
            for channel, req_a, req_c in channels:
                forward = req_c * periods['C'] - req_a * periods['A']
                backward = ab * periods['A'] - cb * periods['C']
                for leg, low, high in [('forward', forward+lo, forward+hi),
                                       ('return', backward-hi, backward-lo)]:
                    key = kind + '_' + leg
                    directions.append(dict(base, channel=channel, direction=key,
                        min_ns=low, max_ns=high, profile_ns=configured[key],
                        residual_min_ns=low-configured[key], residual_max_ns=high-configured[key]))
    output.mkdir(parents=True, exist_ok=False)
    write(output / 'transactions.tsv', transactions)
    write(output / 'directions.tsv', directions)
    (output / 'alignment.json').write_text(json.dumps(evidence, indent=2) + '\n')
    def fingerprint(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    (output / 'manifest.json').write_text(json.dumps(dict(
        command=sys.argv, source_manifest=str(run / 'manifest.json'),
        source_manifest_sha256=fingerprint(run / 'manifest.json'),
        profile=str(profile), profile_sha256=fingerprint(profile),
        configuration_id=model.find('identity').get('configuration_id'),
        selected_cases=selected, periods_ns=periods, routed_periods_ns=routed_periods,
        inputs_sha256={str(p.relative_to(run)): fingerprint(p) for p in run.rglob('*')
                       if p.is_file() and (p.suffix in ('.csv', '.vcd', '.rpt', '.tsv'))},
        note='Conditional routed marker intervals, not a metastability bound. '
             'Profile return delays may include model pipeline latency; residuals are not automatic tuning recommendations.'
    ), indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--cases')
    args = parser.parse_args()
    extract(args.run.expanduser().resolve(), args.output.expanduser().resolve(),
            args.profile, args.cases.split(',') if args.cases else None)


if __name__ == '__main__':
    main()


