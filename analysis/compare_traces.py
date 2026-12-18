"""Compare cycle-based handshake/result summaries, keyed by case and transaction."""
import csv
import json
from pathlib import Path
import sys
from analysis.store import Store, number, output, parser, run


def load(path):
    path = Path(path)
    if path.suffix == '.csv':
        with path.open(newline='') as handle:
            rows = list(csv.DictReader(handle))
    elif path.suffix == '.jsonl':
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    else:
        data = json.loads(path.read_text())
        rows = data if isinstance(data, list) else data.get('events', [data])
    grouped = {}
    for row in rows:
        key = tuple(str(row.get(k, '')) for k in ('case', 'n', 'repetition', 'transaction_id'))
        item = grouped.setdefault(key, {})
        event = row.get('event')
        if event:
            if event in item:
                raise ValueError('Duplicate event without unique transaction identity: ' + event)
            item[event] = number(row.get('cycles_from_start'))
        for field in ('ar_to_r', 'aw_w_to_b', 'core_cycles', 'drain_cycles'):
            if field in row:
                if field in item:
                    raise ValueError('Duplicate counter: ' + field)
                item[field] = number(row[field])
    for item in grouped.values():
        for field, a, b in [('ar_to_r', 'AR', 'R')]:
            if item.get(a) is not None and item.get(b) is not None:
                item[field] = item[b] - item[a]
        if all(item.get(e) is not None for e in ('AW', 'W', 'B')):
            item['aw_w_to_b'] = item['B'] - max(item['AW'], item['W'])
        for field, event in [('core_cycles', 'DONE'), ('drain_cycles', 'DRAIN')]:
            if field not in item and item.get(event) is not None and item.get('START') is not None:
                item[field] = item[event] - item['START']
        if any(item.get(k, 0) is not None and item.get(k, 0) < 0 for k in ('ar_to_r', 'aw_w_to_b', 'core_cycles', 'drain_cycles')):
            raise ValueError('Invalid event ordering')
    return grouped


def compare(ref, cand):
    rows = []
    for key in sorted(set(ref) | set(cand)):
        row = {'identity': key, 'notes': 'Matched exact case/n/repetition/transaction_id; cycle units required.'}
        for field in ('ar_to_r', 'aw_w_to_b', 'core_cycles', 'drain_cycles'):
            a, b = ref.get(key, {}).get(field), cand.get(key, {}).get(field)
            row[field] = {'ref': a, 'cand': b, 'delta': b - a if a is not None and b is not None else None}
        rows.append(row)
    return rows


def main():
    p = parser(__doc__)
    for side in ('ref', 'cand'):
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument('--' + side + '-run')
        g.add_argument('--' + side + '-file', type=Path)
    args = p.parse_args()
    out = output(args)
    store = Store(args.store, args.board, args.memory) if args.ref_run or args.cand_run else None
    sources, loaded = [], []
    for side in ('ref', 'cand'):
        path = getattr(args, side + '_file')
        if path is None:
            identity = getattr(args, side + '_run')
            matches = [r for entries in store.records.values() for key, r in entries.items() if key == identity]
            if len(matches) != 1:
                raise ValueError('Missing or ambiguous run: ' + identity)
            directory = matches[0]['directory']
            paths = [directory / name for name in ('axi_trace.jsonl', 'vcs-axi.jsonl', 'board-axi.jsonl', 'trace_summary.json') if (directory / name).exists()]
            if len(paths) != 1:
                raise ValueError('Expected exactly one trace artifact; use explicit file')
            path = paths[0]
        sources.append(str(path.resolve()))
        trace = load(path)
        # Result counters accompany handshake traces in the producer schemas.
        result_paths = [path.parent / name for name in ('results.jsonl', 'board-results.jsonl', 'vcs-results.jsonl')
                        if (path.parent / name).exists() and path.parent / name != path]
        if len(result_paths) > 1:
            raise ValueError('Ambiguous companion result artifacts')
        if result_paths:
            sources.append(str(result_paths[0].resolve()))
            for key, counters in load(result_paths[0]).items():
                target = trace.setdefault(key, {})
                for field in ('core_cycles', 'drain_cycles'):
                    if field in counters:
                        if field in target and target[field] != counters[field]:
                            raise ValueError('Trace and result counters disagree')
                        target[field] = counters[field]
        loaded.append(trace)
    rows = compare(*loaded)
    report = dict(command=sys.argv, sources=sources, rows=rows,
                  notes='No clock conversion or waveform alignment inferred. Raw VCD requires a cycle summary JSON.')
    (out / 'trace_diff.json').write_text(json.dumps(report, indent=2) + '\n')
    lines = ['# Trace differences', '', report['notes'], '', '| Identity | Metric | Ref | Candidate | Delta |', '| --- | --- | --- | --- | --- |']
    for row in rows:
        for field in ('ar_to_r', 'aw_w_to_b', 'core_cycles', 'drain_cycles'):
            values = [row[field][k] for k in ('ref', 'cand', 'delta')]
            lines.append('| %s | %s | %s |' % (row['identity'], field, ' | '.join('N/A' if v is None else str(v) for v in values)))
    (out / 'trace_diff.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    run(main)
