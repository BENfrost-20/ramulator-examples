"""Read-only catalog loader and shared report utilities (Python 3.8+)."""
import argparse
import csv
import datetime
import json
import math
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
KINDS = {'sim_runs': 'sim_run_id', 'vendor_sims': 'vendor_sim_id',
         'hw_runs': 'hw_run_id', 'builds': 'build_id'}


def number(value):
    if value is None or value == '':
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isdigit():
        return int(value)
    try:
        result = float(value)
        return result if math.isfinite(result) and result >= 0 else None
    except (ValueError, TypeError):
        return None


def parser(description):
    p = argparse.ArgumentParser(description=description)
    p.add_argument('--store', type=Path, default=Path(os.environ.get('THESIS_STORE') or '~/thesis-store'))
    p.add_argument('--board')
    p.add_argument('--memory')
    p.add_argument('--out', type=Path)
    p.add_argument('--allow-in-repo', action='store_true')
    return p


def output(args):
    path = (args.out or args.store.expanduser() / 'reports' /
            datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')).expanduser().resolve()
    if not args.allow_in_repo and (path == ROOT or ROOT in path.parents):
        raise ValueError('Output inside repository requires --allow-in-repo')
    path.mkdir(parents=True, exist_ok=True)
    return path


class Store:
    def __init__(self, path, board=None, memory=None):
        self.path = Path(path).expanduser().resolve()
        self.records = {kind: {} for kind in KINDS}
        with sqlite3.connect((self.path / 'catalog.sqlite').as_uri() + '?mode=ro', uri=True) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA query_only=ON')
            for kind, key in KINDS.items():
                for source in db.execute('SELECT * FROM ' + kind):
                    row = dict(source)
                    if (board and row.get('board') != board) or (memory and row.get('memory') != memory):
                        continue
                    directory = (self.path / row['store_rel_path']).resolve()
                    if self.path not in directory.parents:
                        raise ValueError('Entry escapes store')
                    manifest = directory / 'manifest.json'
                    row['manifest'] = json.loads(manifest.read_text()) if manifest.exists() else {}
                    row['directory'] = directory
                    row['provenance'] = str(manifest)
                    cases = [dict(r) for r in db.execute(
                        'SELECT * FROM case_metrics WHERE entry_kind=? AND entry_id=?', (kind, row[key]))]
                    metric_file = directory / 'case_metrics.tsv'
                    if metric_file.exists():
                        with metric_file.open(newline='') as handle:
                            cases = list(csv.DictReader(handle, delimiter='\t'))
                    results = directory / 'results.jsonl'
                    raw = [json.loads(line) for line in results.read_text().splitlines() if line.strip()] if results.exists() else []
                    row['cases'] = {}
                    for c in cases or raw:
                        name = c.get('case_name') or c.get('case')
                        if not name:
                            continue
                        if name in row['cases']:
                            raise ValueError('Ambiguous repeated case: ' + name)
                        extra = c.get('extra_json') or '{}'
                        extra = json.loads(extra) if isinstance(extra, str) else extra
                        normalized = dict(extra, **c)
                        for target, alias in [('dram_reads', 'axi_reads'), ('dram_writes', 'axi_writes')]:
                            if normalized.get(target) in (None, ''):
                                normalized[target] = normalized.get(alias)
                        normalized['extra_json'] = extra
                        row['cases'][name] = normalized
                    row['results'] = raw
                    self.records[kind][row[key]] = row

    def get(self, kind, identity):
        if identity is None:
            return None
        if identity not in self.records[kind]:
            raise ValueError('Run missing or excluded by filters: ' + identity)
        return self.records[kind][identity]


def pairing_arguments(p):
    for flag in ('hw-run', 'sim-run', 'vcs-run'):
        p.add_argument('--' + flag)


def groups(store, args):
    selected = [store.get(k, i) for k, i in [('hw_runs', args.hw_run), ('sim_runs', args.sim_run), ('vendor_sims', args.vcs_run)]]
    refs = {r['manifest'].get('hw_ref_id') or r.get('hw_ref_id') for r in selected[1:] if r}
    refs.discard(None)
    if args.hw_run:
        refs.add(args.hw_run)
    if len(refs) > 1:
        raise ValueError('Conflicting hardware reference links')
    if any(selected):
        identities = refs or {None}
    else:
        identities = set(store.records['hw_runs'])
        identities.update(r['manifest'].get('hw_ref_id') or r.get('hw_ref_id') for k in ('sim_runs', 'vendor_sims') for r in store.records[k].values())
        identities.discard(None)
    for identity in sorted(identities, key=str):
        choices = []
        for index, kind in enumerate(('hw_runs', 'sim_runs', 'vendor_sims')):
            if selected[index]:
                choices.append([selected[index]])
            elif index == 0:
                choices.append([store.records[kind].get(identity)])
            else:
                found = [r for r in store.records[kind].values() if identity is not None and (r['manifest'].get('hw_ref_id') or r.get('hw_ref_id')) == identity]
                choices.append(found or [None])
        import itertools
        for group in itertools.product(*choices):
            yield group


def provenance(group):
    return '; '.join(r['provenance'] for r in group if r)


def notes(group):
    return '; '.join(json.dumps({'notes': r['manifest'].get('notes', r.get('notes')), 'measurement': r['manifest'].get('measurement')}, sort_keys=True) for r in group if r)


def ratio(a, b):
    return a / b if a is not None and b is not None and b > 0 else None


def write_report(out, name, rows, summary):
    columns = list(rows[0]) if rows else ['notes']
    for suffix, delimiter in [('tsv', '\t'), ('csv', ',')]:
        with (out / (name + '.' + suffix)).open('w', newline='') as handle:
            w = csv.DictWriter(handle, fieldnames=columns, delimiter=delimiter)
            w.writeheader()
            w.writerows(rows)
    summary['command'] = sys.argv
    summary['artifacts'] = [str(out / (name + '.' + ext)) for ext in ('tsv', 'csv')]
    (out / (name + '_summary.json')).write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n')
    def display(v):
        return 'N/A' if v is None else str(v)
    def tex(v):
        return ''.join({'\\': r'\textbackslash{}', '_': r'\_', '%': r'\%', '&': r'\&', '#': r'\#', '$': r'\$', '{': r'\{', '}': r'\}'}.get(c, c) for c in display(v))
    md = ['| ' + ' | '.join(columns) + ' |', '| ' + ' | '.join('---' for _ in columns) + ' |']
    md += ['| ' + ' | '.join(display(r[c]).replace('|', '\\|').replace('\n', ' ') for c in columns) + ' |' for r in rows]
    (out / (name + '.md')).write_text('\n'.join(md) + '\n')
    lines = ['\\begin{tabular}{' + 'l' * len(columns) + '}', ' & '.join(tex(c) for c in columns) + r' \\']
    lines += [' & '.join(tex(r[c]) for c in columns) + r' \\' for r in rows]
    (out / (name + '.tex')).write_text('\n'.join(lines + ['\\end{tabular}']) + '\n')


def run(main):
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit('ERROR: ' + str(exc))
