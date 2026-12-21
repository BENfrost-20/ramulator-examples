"""Read-only catalog loader and shared report utilities (Python 3.8+)."""
import argparse
import csv
import datetime
import json
import itertools
import math
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
KINDS = {'sim_runs': 'sim_run_id', 'vendor_sims': 'vendor_sim_id',
         'hw_runs': 'hw_run_id', 'builds': 'build_id'}


def number(value):
    if value is None or value == '' or isinstance(value, bool):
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
        p.add_argument('--' + flag, action='append', help='Repeat for multiple runs/targets')
    p.add_argument('--allow-mismatch', action='store_true')
    p.add_argument('--reports', nargs='+', type=Path, default=[],
                   help='Merge summary JSON files or report directories instead of reading the store')


def _single_groups(store, args):
    selected = [store.get(k, i) for k, i in [('hw_runs', args.hw_run), ('sim_runs', args.sim_run), ('vendor_sims', args.vcs_run)]]
    refs = {r['manifest'].get('hw_ref_id') or r.get('hw_ref_id') for r in selected[1:] if r}
    refs.discard(None)
    if args.hw_run:
        refs.add(args.hw_run)
    if len(refs) > 1:
        # Link disagreements are warnings, not explicit measurement mismatches.
        refs = {args.hw_run} if args.hw_run else {None}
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
        for group in itertools.product(*choices):
            yield group


def groups(store, args):
    """Keep the original single-selection behavior; partition multi-target selections."""
    selections = []
    for kind, field in (('hw_runs', 'hw_run'), ('sim_runs', 'sim_run'), ('vendor_sims', 'vcs_run')):
        value = getattr(args, field, None)
        ids = value if isinstance(value, list) else ([value] if value else [])
        selections.append([store.get(kind, identity) for identity in ids])
    if all(len(items) <= 1 for items in selections):
        single = argparse.Namespace(**vars(args))
        for field, items, kind in zip(('hw_run', 'sim_run', 'vcs_run'), selections,
                                      ('hw_runs', 'sim_runs', 'vendor_sims')):
            setattr(single, field, items[0][KINDS[kind]] if items else None)
        yield from _single_groups(store, single)
        return
    # Null links can be paired by target when multiple targets are explicitly selected.
    targets = sorted({(r.get('board'), r.get('memory')) for items in selections for r in items}, key=str)
    for board, memory in targets:
        choices = []
        for kind, items in zip(('hw_runs', 'sim_runs', 'vendor_sims'), selections):
            candidates = items if items else list(store.records[kind].values())
            choices.append([r for r in candidates if (r.get('board'), r.get('memory')) == (board, memory)] or [None])
        for group in itertools.product(*choices):
            hw = group[0]
            if hw and any(r and r['manifest'].get('hw_ref_id') not in (None, '', hw['hw_run_id']) for r in group[1:]):
                continue
            yield group


POSITIVE = {'pass', 'passed', 'ok', 'complete'}
TRAFFIC = ('axi_reads', 'axi_writes', 'dram_reads', 'dram_writes')


def warning(messages, message):
    if message not in messages:
        messages.append(message)
        print('WARNING: ' + message, file=sys.stderr)


def exclusion(record, case=None):
    """Reject explicit failures; missing status remains visible as a warning."""
    if record is None or case == {}:
        return 'missing case/run'
    data = case if case is not None else record['manifest']
    if record['manifest'].get('exit_code') not in (None, '', 0, '0'):
        return 'run has nonzero exit code'
    functional = record['manifest'].get('functional_status')
    if functional not in (None, '') and str(functional).lower() not in POSITIVE:
        return 'run functional_status is not positive'
    code = data.get('exit_code')
    if code not in (None, '', 0, '0'):
        return 'nonzero exit code'
    for key in ('status', 'functional_status'):
        value = data.get(key)
        if value not in (None, '') and str(value).lower() not in POSITIVE:
            return key + ' is not positive'
    return ''


def target(group):
    record = next((r for r in group if r), {})
    return '/'.join(str(record.get(key) or 'unknown') for key in ('board', 'memory'))


def comparison_id(group):
    return '|'.join(str(r.get(KINDS[kind]) or '-') if r else '-'
                    for kind, r in zip(('hw_runs', 'sim_runs', 'vendor_sims'), group))


def validate(group, args, messages):
    """Only explicit parameter, clock and memory disagreements block comparison."""
    mismatches = []
    for label, record in zip(('HW', 'Sim', 'VCS'), group):
        if not record:
            warning(messages, label + ': missing run')
            continue
        manifest = record['manifest']
        identity = str(record.get(next(k for k in KINDS.values() if k in record), label))
        if label != 'HW' and not (manifest.get('hw_ref_id') or record.get('hw_ref_id')):
            warning(messages, identity + ': hw_ref_id is null; pairing is not verified')
        link = manifest.get('hw_ref_id') or record.get('hw_ref_id')
        if label != 'HW' and link and group[0] and link != group[0].get('hw_run_id'):
            warning(messages, identity + ': hardware reference link differs from selected HW')
        if exclusion(record):
            warning(messages, identity + ': excluded: ' + exclusion(record))
        for key in ('board', 'memory'):
            if not manifest.get(key, record.get(key)):
                warning(messages, identity + ': missing ' + key)
        if not any(manifest.get(k) is not None for k in ('clock_ns', 'period_ns', 'kernel_clock_mhz')):
            warning(messages, identity + ': missing clock metadata')
        if not record['cases']:
            warning(messages, identity + ': missing case metadata')
        for name, case in record['cases'].items():
            if not parameters(case):
                warning(messages, identity + '/' + name + ': missing parameters')
            if exclusion(record, case):
                warning(messages, identity + '/' + name + ': excluded: ' + exclusion(record, case))
            if not any(case.get(k) not in (None, '') for k in ('status', 'functional_status')):
                warning(messages, identity + '/' + name + ': missing status metadata')
    for left, right in itertools.combinations([r for r in group if r], 2):
        lm, rm = left['manifest'], right['manifest']
        a, b = lm.get('memory', left.get('memory')), rm.get('memory', right.get('memory'))
        if a and b and a != b:
            mismatches.append('memory')
        a, b = clock(lm), clock(rm)
        if a is not None and b is not None and not math.isclose(a, b, rel_tol=1e-9):
            mismatches.append('clock')
        for name in set(left['cases']) & set(right['cases']):
            a, b = parameters(left['cases'][name]), parameters(right['cases'][name])
            for key in set(a) & set(b):
                av, bv = number(a[key]), number(b[key])
                if (av != bv if av is not None and bv is not None else str(a[key]) != str(b[key])):
                    mismatches.append(name + ': parameter ' + key)
            if set(a) != set(b):
                warning(messages, name + ': incomplete parameter metadata across sources')
            a = left['cases'][name].get('memory') or lm.get('memory') or left.get('memory')
            b = right['cases'][name].get('memory') or rm.get('memory') or right.get('memory')
            if a and b and a != b:
                mismatches.append(name + ': memory')
            a, b = clock(left['cases'][name]), clock(right['cases'][name])
            a = a if a is not None else clock(lm)
            b = b if b is not None else clock(rm)
            if a is not None and b is not None and not math.isclose(a, b, rel_tol=1e-9):
                mismatches.append(name + ': clock')
        if set(left['cases']) != set(right['cases']):
            warning(messages, comparison_id(group) + ': case coverage differs across sources')
    if mismatches:
        message = 'Explicit mismatch: ' + ', '.join(sorted(set(mismatches)))
        if not getattr(args, 'allow_mismatch', False):
            raise ValueError(message + '; use --allow-mismatch to override')
        warning(messages, message + ' (allowed)')
    return sorted(set(mismatches))


def parameters(case):
    result = {key: value for key, value in (case.get('parameters') or {}).items() if value not in (None, '')}
    for key in ('mode', 'words', 'operations', 'stride', 'seed', 'n'):
        if case.get(key) not in (None, ''):
            result[key] = case[key]
    return result


def clock(manifest):
    for key in ('clock_ns', 'period_ns'):
        if number(manifest.get(key)) is not None:
            return number(manifest[key])
    mhz = number(manifest.get('kernel_clock_mhz'))
    return 1000 / mhz if mhz else None


def timing(record):
    manifest = record['manifest'] if record else {}
    result = dict(manifest.get('timing') or {})
    for key, value in manifest.items():
        if key.endswith('_time_s') or key == 'jobs':
            result[key] = value
    return result


def provenance(group):
    return '; '.join(r['provenance'] for r in group if r)


def notes(group):
    return '; '.join(json.dumps({'notes': r['manifest'].get('notes', r.get('notes')), 'measurement': r['manifest'].get('measurement')}, sort_keys=True) for r in group if r)


def ratio(a, b):
    return a / b if a is not None and b is not None and b > 0 else None


def write_report(out, name, rows, summary, extra_artifacts=()):
    from analysis.reporting import tables, render
    generated = []
    datasets = [(name, rows)]
    if name == 'speedup':
        datasets.append(('speedup_cases', summary.get('case_records', [])))
    for stem, data in datasets:
        columns = list(dict.fromkeys(key for row in data for key in row)) if data else ['case_name', 'notes']
        for suffix, delimiter in [('tsv', '\t'), ('csv', ',')]:
            path = out / (stem + '.' + suffix)
            with path.open('w', newline='', encoding='utf-8') as handle:
                w = csv.DictWriter(handle, fieldnames=columns, delimiter=delimiter)
                w.writeheader()
                w.writerows(data)
            generated.append(path)
    md, tex_files = render(tables(name, rows, summary.get('case_records', [])))
    (out / (name + '.md')).write_text(md, encoding='utf-8')
    generated.append(out / (name + '.md'))
    for stem, tex in tex_files.items():
        path = out / (stem + '.tex')
        path.write_text(tex, encoding='utf-8')
        generated.append(path)
    summary.update(command=sys.argv, schema_version=2, records=rows)
    generated += [Path(path) for path in extra_artifacts if Path(path).is_file()]
    generated.append(out / (name + '_summary.json'))
    summary['artifacts'] = sorted(set(str(path.resolve()) for path in generated))
    (out / (name + '_summary.json')).write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n')


def report_inputs(args, name, include_cases=False):
    """Import self-contained reports without requiring the original store to exist."""
    paths = set()
    for path in getattr(args, 'reports', []):
        path = path.expanduser().resolve()
        matches = list(path.rglob(name + '_summary.json')) if path.is_dir() else [path]
        if not matches:
            raise ValueError('No ' + name + ' summaries found in ' + str(path))
        paths.update(matches)
    rows, messages, sources, case_rows = [], [], [], []
    for path in sorted(paths):
        data = json.loads(path.read_text())
        records = data.get('records')
        if records is None:
            raise ValueError('Summary lacks records; regenerate using schema version 2: ' + str(path))
        if data.get('report') != name:
            raise ValueError('Wrong report type: ' + str(path))
        for message in data.get('warnings', []):
            warning(messages, message)
        rows.extend(records)
        if include_cases:
            if 'case_records' not in data:
                warning(messages, str(path) + ': no per-case timings; regenerate from the source store')
            case_rows.extend(data.get('case_records', []))
        sources.append(str(path))
    # Selecting a folder and one of its summaries must not duplicate observations.
    def unique_rows(records):
        unique = {}
        for row in records:
            board, _, memory = row.get('target', '').partition('/')
            if (args.board and board != args.board) or (args.memory and memory != args.memory):
                continue
            key = (row.get('target'), row.get('comparison'), row.get('row_kind'), row.get('case_name'))
            if key in unique and unique[key] != row:
                raise ValueError('Conflicting imported report rows: ' + str(key))
            unique[key] = row
        return list(unique.values())
    result = (unique_rows(rows), messages, sources)
    return result + (unique_rows(case_rows),) if include_cases else result


def run(main):
    try:
        main()
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit('ERROR: ' + str(exc))
