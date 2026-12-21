#!/usr/bin/env python3
"""Index external experiment manifests and export reviewable TSV ledgers."""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys


ROOT = Path(__file__).resolve().parents[1]
TABLES = {
    'builds': 'build_id date_utc kernel board memory clock_ns ila_enabled variant code_commit bambu_rev vivado_ver timing_ok xclbin_sha256 local_state artifacts_count store_rel_path notes'.split(),
    'hw_runs': 'hw_run_id date_utc build_id board memory hacc_node booking_id run_kind has_vcd cases_passed cases_total local_state artifacts_count store_rel_path notes'.split(),
    'sim_runs': 'sim_run_id date_utc sim_kind board memory code_commit bambu_rev ramulator_rev verilator_ver yaml_config hw_ref_id has_vcd cases_passed cases_total mape_core mape_axi local_state artifacts_count store_rel_path notes'.split(),
    'vendor_sims': 'vendor_sim_id date_utc simulator board memory build_id code_commit has_vcd cases_passed cases_total local_state artifacts_count store_rel_path notes'.split(),
}
ARTIFACTS = 'rel_path role size_bytes sha256 present_local'.split()
TIMING_COLUMNS = {
    'builds': 'total_time_s hls_time_s impl_time_s jobs'.split(),
    'hw_runs': 'total_time_s program_time_s exec_time_s'.split(),
    'sim_runs': 'total_time_s build_time_s exec_time_s jobs'.split(),
    'vendor_sims': 'total_time_s build_time_s exec_time_s jobs'.split(),
}
for kind, columns in TIMING_COLUMNS.items():
    TABLES[kind] += columns + ['timing_phases_json']
LEDGER_COLUMNS = {kind: [name for name in columns if name != 'timing_phases_json']
                  for kind, columns in TABLES.items()}
METRICS = 'case_name status core_cycles drain_cycles dram_reads dram_writes mape extra_json wall_time_s build_time_s exec_time_s'.split()
INTEGERS = set('ila_enabled timing_ok has_vcd cases_passed cases_total artifacts_count core_cycles drain_cycles dram_reads dram_writes size_bytes present_local jobs'.split())
REALS = {'clock_ns', 'mape_core', 'mape_axi', 'mape', 'total_time_s', 'hls_time_s',
         'impl_time_s', 'build_time_s', 'exec_time_s', 'wall_time_s', 'program_time_s'}


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def write_tsv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.writer(handle, delimiter='\t', lineterminator='\n')
        writer.writerow(columns)
        writer.writerows(rows)
    temporary.replace(path)


def read_rows(path, delimiter='\t'):
    with path.open(newline='', encoding='utf-8') as handle:
        return list(csv.DictReader(handle, delimiter=delimiter))


def safe_file(entry, relative):
    path = Path(relative)
    if not relative or path.is_absolute() or '..' in path.parts:
        raise ValueError(f'Unsafe artifact path: {relative!r}')
    target = entry / path
    if entry.resolve() not in target.resolve().parents:
        raise ValueError(f'Artifact escapes entry: {relative}')
    return target


def role(path):
    name = path.name.lower()
    if name.endswith(('.xclbin', '.xo')):
        return 'bitstream'
    if name.endswith(('.vcd', '.vcd.zst', '.fst')):
        return 'waveform'
    if name == 'manifest.json':
        return 'manifest'
    if name.endswith(('.tsv', '.csv')):
        return 'metrics'
    if name.endswith(('.log', '.log.gz', '.log.zst')):
        return 'log'
    if path.stat().st_mode & 0o111:
        return 'executable'
    return 'other'


def inventory(entry):
    """Refresh local files, retaining remote and formerly local file identities."""
    rows = {}
    index = entry / 'artifacts.tsv'
    if index.exists():
        for row in read_rows(index):
            safe_file(entry, row['rel_path'])
            if row['rel_path'] != 'artifacts.tsv':
                row['present_local'] = 0
                rows[row['rel_path']] = row
    for path in sorted(entry.rglob('*')):
        if path.is_file() and path != index:
            relative = path.relative_to(entry).as_posix()
            safe_file(entry, relative)
            rows[relative] = dict(rel_path=relative, role=role(path),
                                  size_bytes=path.stat().st_size, sha256=digest(path), present_local=1)
    return [rows[key] for key in sorted(rows)]


def typed(column, value):
    if value is None or value == '':
        return None
    if column in INTEGERS:
        result = int(value)
        if isinstance(value, float) and result != value:
            raise ValueError(f'{column} must be an integer')
        return result
    if column in REALS:
        return float(value)
    if not isinstance(value, str):
        raise ValueError(f'{column} must be a string')
    return value


def case_metrics(entry):
    path = entry / 'case_metrics.tsv'
    summary = not path.exists()
    if summary:
        path = entry / 'summary.csv'
    if not path.exists():
        return []
    rows = []
    for source in read_rows(path, ',' if summary else '\t'):
        row = dict(source)
        if summary:
            row['case_name'] = row.pop('test_name')
            row['core_cycles'] = row.pop('total_sim_cycles', '')
            row['dram_reads'] = row.pop('dram_read_reqs', '')
            row['dram_writes'] = row.pop('dram_write_reqs', '')
        if not row.get('case_name'):
            raise ValueError(f'Missing case_name in {path}')
        extra = json.loads(row.get('extra_json') or '{}')
        if not isinstance(extra, dict):
            raise ValueError('extra_json must be a JSON object')
        extra.update({key: value for key, value in row.items() if key not in METRICS})
        row['extra_json'] = json.dumps(extra, sort_keys=True, separators=(',', ':'))
        rows.append([typed(key, row.get(key)) for key in METRICS])
    return rows


def schema(db):
    for table, columns in TABLES.items():
        definitions = []
        for index, name in enumerate(columns):
            datatype = 'INTEGER' if name in INTEGERS else 'REAL' if name in REALS else 'TEXT'
            definitions.append(f'{name} {datatype}' + (' PRIMARY KEY' if index == 0 else ''))
        db.execute(f'CREATE TABLE IF NOT EXISTS {table} ({", ".join(definitions)})')
    for table, fields, key in (
        ('artifacts', ARTIFACTS, 'rel_path'), ('case_metrics', METRICS, 'case_name'),
    ):
        definitions = ['entry_kind TEXT', 'entry_id TEXT']
        for name in fields:
            datatype = 'INTEGER' if name in INTEGERS else 'REAL' if name in REALS else 'TEXT'
            definitions.append(f'{name} {datatype}')
        db.execute(f'CREATE TABLE IF NOT EXISTS {table} ({", ".join(definitions)}, '
                   f'PRIMARY KEY (entry_kind, entry_id, {key}))')


def prepare(entry, kind, store, refresh_artifacts=True):
    entry = entry.resolve()
    if entry.parent != store / kind:
        raise ValueError(f'Entry must be a direct child of {store / kind}')
    manifest = json.loads((entry / 'manifest.json').read_text(encoding='utf-8'))
    columns = TABLES[kind]
    if not isinstance(manifest, dict) or manifest.get(columns[0]) != entry.name:
        raise ValueError(f'manifest must contain {columns[0]} matching directory name {entry.name}')
    if not isinstance(manifest.get('date_utc'), str) or not manifest['date_utc'].strip():
        raise ValueError('manifest must contain a nonempty date_utc string')
    if refresh_artifacts or not (entry / 'artifacts.tsv').exists():
        artifacts = inventory(entry)
    else:
        artifacts = read_rows(entry / 'artifacts.tsv')
        for row in artifacts:
            row['present_local'] = int(safe_file(entry, row['rel_path']).is_file())
    present = sum(int(row['present_local']) for row in artifacts)
    derived = dict(manifest, artifacts_count=len(artifacts), store_rel_path=f'{kind}/{entry.name}',
                   local_state='local' if present == len(artifacts) else 'partial' if present else 'remote')
    timing = manifest.get('timing', {})
    if not isinstance(timing, dict):
        raise ValueError('timing must be a JSON object')
    for key in TIMING_COLUMNS[kind]:
        if key not in manifest:
            derived[key] = timing.get(key)
    if 'phases_s' in manifest or 'phases_s' in timing:
        phases = manifest.get('phases_s', timing.get('phases_s'))
        if phases is not None and not isinstance(phases, dict):
            raise ValueError('phases_s must be a JSON object or null')
        derived['timing_phases_json'] = (json.dumps(phases, sort_keys=True, separators=(',', ':'))
                                         if phases is not None else None)
    values = [typed(key, derived.get(key)) for key in columns]
    metrics = case_metrics(entry)
    return entry, values, artifacts, metrics


def upsert(db, kind, prepared):
    entry, values, artifacts, metrics = prepared
    columns = TABLES[kind]
    db.execute(f'INSERT OR REPLACE INTO {kind} VALUES ({",".join("?" for _ in columns)})', values)
    for table, fields, rows in (
        ('artifacts', ARTIFACTS, [[row[key] for key in ARTIFACTS] for row in artifacts]),
        ('case_metrics', METRICS, metrics),
    ):
        db.execute(f'DELETE FROM {table} WHERE entry_kind=? AND entry_id=?', (kind, entry.name))
        db.executemany(f'INSERT INTO {table} VALUES ({",".join("?" for _ in range(len(fields) + 2))})',
                       [[kind, entry.name, *row] for row in rows])


def export(db, ledger, kinds):
    for kind in kinds:
        columns = LEDGER_COLUMNS[kind]
        rows = db.execute(f'SELECT {", ".join(columns)} FROM {kind} ORDER BY date_utc, {columns[0]}').fetchall()
        write_tsv(ledger / f'{kind}.tsv', columns, rows)


def verify(entry):
    errors = []
    # Producer inventories remain immutable on partial mirrors. Consult the
    # local index for availability, but retain the producer's expected hashes.
    availability = {}
    database = entry.parent.parent / 'catalog.sqlite'
    if database.is_file():
        with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
            availability = dict(db.execute(
                'SELECT rel_path, present_local FROM artifacts WHERE entry_kind=? AND entry_id=?',
                (entry.parent.name, entry.name)))
    for row in read_rows(entry / 'artifacts.tsv'):
        path = safe_file(entry, row['rel_path'])
        if not path.is_file() and not int(availability.get(row['rel_path'], row['present_local'])):
            continue
        if not path.is_file():
            errors.append(f'Missing artifact: {path}')
        elif digest(path) != row['sha256']:
            errors.append(f'SHA256 mismatch: {path}')
    if errors:
        raise ValueError('\n'.join(errors))


def print_query(cursor):
    writer = csv.writer(sys.stdout, delimiter='\t', lineterminator='\n')
    writer.writerow([column[0] for column in cursor.description])
    writer.writerows(cursor)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--store', type=Path, default=Path(os.environ.get('THESIS_STORE') or '~/thesis-store'))
    parser.add_argument('--ledger-dir', type=Path, default=ROOT / 'ledger')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('init', 'sync', 'register', 'verify', 'list', 'query'):
        command = commands.add_parser(name)
        # Accept location overrides before or after the subcommand.
        command.add_argument('--store', type=Path, default=argparse.SUPPRESS)
        command.add_argument('--ledger-dir', type=Path, default=argparse.SUPPRESS)
        if name in ('register', 'verify'):
            command.add_argument('entry_dir', type=Path)
        if name in ('register', 'list'):
            command.add_argument('--kind', choices=TABLES, required=True)
        if name in ('register', 'sync'):
            command.add_argument('--no-ledger', action='store_true',
                                 help='Update the external catalog without exporting Git-tracked ledgers')
        if name == 'query':
            command.add_argument('--sql', required=True)
        if name == 'sync':
            command.add_argument('--refresh-artifacts', action='store_true',
                                 help='Refresh and rewrite existing artifact inventories')
    args = parser.parse_args(argv)
    store = args.store.expanduser().resolve()
    ledger = args.ledger_dir.expanduser().resolve()
    try:
        if args.command == 'verify':
            verify(args.entry_dir.resolve())
            return 0
        if store == ROOT or ROOT in store.parents:
            raise ValueError('Artifact store must be outside the repository')
        database = store / 'catalog.sqlite'
        if args.command in ('query', 'list'):
            with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
                db.execute('PRAGMA query_only=ON')
                if args.command == 'query':
                    if args.sql.lstrip().split(None, 1)[0].upper() not in ('SELECT', 'WITH'):
                        raise ValueError('Only SELECT/WITH read-only queries are allowed')
                    print_query(db.execute(args.sql))
                else:
                    key = TABLES[args.kind][0]
                    print_query(db.execute(f'SELECT {key}, date_utc, board, memory, local_state, artifacts_count '
                                          f'FROM {args.kind} ORDER BY date_utc, {key}'))
            return 0
        prepared = []
        if args.command == 'register':
            prepared.append((args.kind, prepare(args.entry_dir, args.kind, store)))
        elif args.command == 'sync':
            for kind in TABLES:
                for path in sorted((store / kind).glob('*/manifest.json')):
                    prepared.append((kind, prepare(path.parent, kind, store, args.refresh_artifacts)))
        for kind in TABLES:
            (store / kind).mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(database) as db:
            with db:
                db.execute('BEGIN')
                if args.command == 'sync':
                    for table in (*TABLES, 'artifacts', 'case_metrics'):
                        db.execute(f'DROP TABLE IF EXISTS {table}')
                schema(db)
                for kind, item in prepared:
                    upsert(db, kind, item)
            for kind, (entry, _, artifacts, _) in prepared:
                if (args.command == 'register' or args.refresh_artifacts
                        or not (entry / 'artifacts.tsv').exists()):
                    write_tsv(entry / 'artifacts.tsv', ARTIFACTS,
                              [[row[key] for key in ARTIFACTS] for row in artifacts])
            if args.command == 'init':
                for kind, columns in TABLES.items():
                    if not (ledger / f'{kind}.tsv').exists():
                        export(db, ledger, [kind])
            elif not args.no_ledger:
                export(db, ledger, [args.kind] if args.command == 'register' else TABLES)
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, sqlite3.Error, sqlite3.Warning) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
