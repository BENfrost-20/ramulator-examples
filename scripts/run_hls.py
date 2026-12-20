#!/usr/bin/env python3
"""Run HLS suites in scratch and promote lightweight evidence to the store."""
import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
SUITES = ['smoke', 'micro', 'openmp', 'gapbs', 'polybench', 'machsuite']
COLUMNS = 'board test_name status total_sim_cycles wall_time_s dram_read_reqs dram_write_reqs yaml_config log_file'.split()
METRICS = 'case_name status core_cycles drain_cycles dram_reads dram_writes wall_time_s build_time_s exec_time_s extra_json'.split()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def write_table(path, columns, rows, delimiter=','):
    with path.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, columns, delimiter=delimiter, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', required=True, choices=['xcu250', 'xcu280', 'xcu55c'])
    parser.add_argument('--memory', required=True, choices=['hbm', 'ddr'])
    parser.add_argument('--profile', choices=['smoke', 'quick', 'full', 'custom'], default='smoke')
    parser.add_argument('--suites', default='')
    parser.add_argument('--tests', action='append', default=[])
    parser.add_argument('--config', type=Path)
    parser.add_argument('--jobs', default=os.environ.get('J') or '8')
    parser.add_argument('--tag', default='')
    parser.add_argument('--notes', default='')
    parser.add_argument('--strict-submodules', action='store_true')
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument('--compare', action='store_true')
    comparison.add_argument('--no-compare', action='store_true')
    for flag in ('dry-run', 'skip-pin-check', 'update-ledger'):
        parser.add_argument('--' + flag, action='store_true')
    parser.add_argument('--store', type=Path, default=Path(os.environ.get('THESIS_STORE') or '~/thesis-store'))
    parser.add_argument('--work-root', type=Path,
                        default=Path(os.environ.get('WORK_ROOT') or os.environ.get('TMPDIR') or '/tmp'))
    parser.add_argument("--detach", action="store_true")
    parser.add_argument("--session")
    args = parser.parse_args(argv)
    boards = {item['name']: item for item in json.loads((ROOT / 'boards.json').read_text())}
    if args.board not in boards:
        parser.error('Board is not registered in boards.json')
    if (args.board, args.memory) in (('xcu55c', 'ddr'), ('xcu250', 'hbm')):
        parser.error('Unsupported board/memory combination')
    if args.board == 'xcu280' and args.memory == 'ddr' and args.config is None:
        parser.error('xcu280 DDR requires explicit --config PATH')
    if not re.fullmatch(r'[1-9][0-9]*', str(args.jobs)):
        parser.error('--jobs/J must be a positive integer')
    args.jobs = int(args.jobs)
    if args.tag and not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}', args.tag):
        parser.error('--tag must contain 1-64 letters, digits, dots, underscores or hyphens')
    if args.config:
        args.config = args.config.expanduser().resolve()
        if not args.config.is_file():
            parser.error('--config must name a readable YAML file')
    if args.profile == 'custom':
        if not args.suites and not args.tests:
            parser.error('custom requires --suites and/or --tests')
        suites = args.suites.split(',') if args.suites else SUITES[:]
    else:
        if args.suites:
            parser.error('--suites requires --profile custom')
        suites = {'smoke': SUITES[:1], 'quick': SUITES[:2], 'full': SUITES}[args.profile]
    selected = []
    for suite in suites:
        if suite not in SUITES or suite in selected:
            parser.error('Invalid or duplicate suite: ' + suite)
        if suite in ('polybench', 'machsuite'):
            sources = ROOT / suite / 'sources'
            if not sources.is_dir() or not any(sources.iterdir()):
                message = suite + '/sources submodule is uninitialized'
                if args.strict_submodules:
                    parser.error(message)
                print('WARNING: skipping ' + message, file=sys.stderr)
                continue
        if not (ROOT / suite / 'run.sh').is_file():
            parser.error('Missing suite runner: ' + suite)
        selected.append(suite)
    args.store = args.store.expanduser().resolve()
    args.work_root = args.work_root.expanduser().resolve()
    for path in (args.store, args.work_root):
        if path == ROOT or ROOT in path.parents:
            parser.error('Store and work root must be outside the repository')
    if any(ch.isspace() for ch in str(args.work_root)):
        parser.error('Work root must not contain whitespace (Bambu requirement)')
    return args, selected, boards[args.board]['default_ramulator_yaml']


def copy_evidence(run, destination):
    """Copy only known metadata/logs, never work/obj_dir or waveform files."""
    for name in ('metadata.json', 'summary.csv', '.complete'):
        if (run / name).is_file():
            destination.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(run / name, destination / name)
    for folder in ('cases', 'logs', 'config_snapshot'):
        for path in sorted((run / folder).rglob('*')):
            if not path.is_file() or 'inputs' in path.relative_to(run).parts:
                continue
            if not path.name.endswith(('.json', '.yaml', '.yml', '.log', '.log.gz', '.txt', '.xml', '.csv')):
                continue
            target = destination / path.relative_to(run)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def collect(scratch, entry):
    summary, metrics = [], []
    seen = set()
    for run in sorted(scratch.glob('run_*')):
        if not run.is_dir():
            continue
        relative = Path('suite_runs') / run.name
        copy_evidence(run, entry / relative)
        source = run / 'summary.csv'
        if not source.exists():
            continue
        metadata = json.loads((run / 'metadata.json').read_text()) if (run / 'metadata.json').exists() else {}
        with source.open(newline='', encoding='utf-8') as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != COLUMNS:
                raise ValueError('Unexpected summary.csv schema: ' + str(source))
            for source_row in reader:
                row = dict(source_row)
                name = row['test_name']
                if name in seen:
                    raise ValueError('Duplicate case name across suites: ' + name)
                seen.add(name)
                for field in ('log_file', 'yaml_config'):
                    if row[field]:
                        path = Path(row[field])
                        if path.is_absolute() or '..' in path.parts:
                            raise ValueError('Unsafe summary artifact path: ' + row[field])
                        row[field] = (relative / path).as_posix()
                summary.append(row)
                details = metadata.get('cases', {}).get(name, {})
                metrics.append(dict(case_name=name, status=row['status'], core_cycles=row['total_sim_cycles'],
                                    drain_cycles='', dram_reads=row['dram_read_reqs'], dram_writes=row['dram_write_reqs'],
                                    wall_time_s=row['wall_time_s'], build_time_s='', exec_time_s='',
                                    extra_json=json.dumps(dict(details, suite=metadata.get('suite'),
                                                               log_file=row['log_file']), sort_keys=True)))
    write_table(entry / 'summary.csv', COLUMNS, summary)
    write_table(entry / 'case_metrics.tsv', METRICS, metrics, '\t')
    return summary


def execute(args, suites, default_yaml):
    started = time.perf_counter()
    now = datetime.now(timezone.utc)
    identity = '{}_{}_{}_hls-{}{}'.format(now.strftime('%Y%m%d_%H%M%S'), args.board, args.memory,
                                          args.profile, '-' + args.tag if args.tag else '')
    scratch = args.work_root / 'verilator' / identity
    entry = args.store / 'sim_runs' / identity
    if entry.exists():
        raise ValueError('Store entry already exists: ' + str(entry))
    scratch.mkdir(parents=True, exist_ok=False)
    print(json.dumps(dict(suites=suites, board=args.board, memory=args.memory,
                          yaml=str(args.config) if args.config else default_yaml, jobs=args.jobs,
                          scratch_dir=str(scratch), store_entry=str(entry)), indent=2), flush=True)
    env = dict(os.environ, RAMULATOR_BATCH=str(scratch), J=str(args.jobs),
               THESIS_STORE=str(args.store), PYTHONDONTWRITEBYTECODE='1')
    check = ['bash', str(ROOT / 'scripts/00_check_env.sh')]
    if not args.skip_pin_check:
        check += ['--require-sim', '--strict-pin']
    result = subprocess.run(check, cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True)
    (scratch / 'env_check.json').write_text(result.stdout, encoding='utf-8')
    if result.returncode:
        raise ValueError('Environment verification failed; see ' + str(scratch / 'env_check.json'))
    evidence = json.loads(result.stdout)
    evidence['pin_check_skipped'] = args.skip_pin_check
    env.update(HLS_SCRATCH_RESULTS=str(scratch),
               PYTHONPATH=os.pathsep.join([str(ROOT / 'scripts/hls_runtime'), str(ROOT),
                                          os.environ.get('PYTHONPATH', '')]))
    phases, suite_status = {}, {}
    for suite in suites:
        command = ['bash', str(ROOT / suite / 'run.sh'), '--board', args.board]
        if args.config:
            command += ['--config', str(args.config)]
        for pattern in args.tests:
            command += ['--tests', pattern]
        if not args.compare:
            command.append('--no-compare')
        if args.dry_run:
            command.append('--dry-run')
        before = time.perf_counter()
        with (scratch / (suite + '.log')).open('w', encoding='utf-8') as log:
            print('Running: ' + repr(command), flush=True)
            outcome = subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        phases[suite] = time.perf_counter() - before
        suite_status[suite] = outcome.returncode
        print('{}: exit {} (log: {})'.format(suite, outcome.returncode, scratch / (suite + '.log')), flush=True)
    failed = any(suite_status.values())
    if args.dry_run:
        return int(failed)
    if args.compare:
        sys.path.insert(0, str(ROOT))
        from tools.golden import compare
        for run in sorted(scratch.glob('run_*')):
            if (run / '.complete').exists():
                try:
                    failed |= bool(compare(run, ROOT / 'results'))
                except (OSError, ValueError, KeyError) as exc:
                    print('ERROR: Golden comparison failed: ' + str(exc), file=sys.stderr)
                    failed = True
    entry.mkdir(parents=True, exist_ok=False)
    write_json(entry / 'env_check.json', evidence)
    rows = collect(scratch, entry)
    for suite in suites:
        shutil.copyfile(scratch / (suite + '.log'), entry / (suite + '.log'))
    tools = evidence.get('tools', {})
    manifest = dict(sim_run_id=identity, date_utc=now.isoformat(), sim_kind='hls',
                    board=args.board, memory=args.memory, code_commit=evidence.get('repo', {}).get('commit'),
                    bambu_rev=tools.get('bambu', {}).get('revision'),
                    ramulator_rev=tools.get('ramulator2', {}).get('revision'),
                    verilator_ver=tools.get('verilator', {}).get('version'),
                    yaml_config=str(args.config) if args.config else default_yaml, has_vcd=False,
                    cases_passed=sum(row['status'] == 'PASS' for row in rows), cases_total=len(rows),
                    local_state='full_local', notes=args.notes, suite_exit_codes=suite_status,
                    timing=dict(total_time_s=time.perf_counter() - started, exec_time_s=sum(phases.values()),
                                jobs=args.jobs, phases_s=phases))
    write_json(entry / 'manifest.json', manifest)
    command = [sys.executable, '-B', str(ROOT / 'scripts/catalog.py'), 'register', str(entry),
               '--kind', 'sim_runs', '--store', str(args.store)]
    if not args.update_ledger:
        command.append('--no-ledger')
    registered = subprocess.run(command, cwd=ROOT).returncode
    return int(failed or registered or any(row['status'] != 'PASS' for row in rows))


def main(argv=None):
    try:
        parsed = arguments(argv)
        a = parsed[0]
        if a.detach and not a.dry_run:
            sys.path.insert(0, str(ROOT / 'scripts'))
            from detached import launch
            return launch(ROOT, '02_run_hls.sh', argv, a.work_root,
                          a.session or 'run_hls-' + str(os.getpid()))
        return execute(*parsed)
    except (OSError, ValueError, KeyError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
