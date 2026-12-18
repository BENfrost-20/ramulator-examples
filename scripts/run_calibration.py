#!/usr/bin/env python3
"""Run calibration-only MDPI simulations; cycles are not automatically ILA-aligned."""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.run_hls import write_json, write_table, METRICS


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__, epilog='Case file schema: JSON list of '
        '{"name":"probe","source":"kernel.c","entry":"kernel","args":{"n":"16"}}. '
        'Source paths are relative to the case file; args maps C parameter names to Bambu '
        'testbench XML values (including pointer initializer strings). Optional flags is a '
        'list of extra Bambu arguments. Defaults are the single and banked memory probes. '
        'Custom cases are added to defaults; --cases selects from the combined set. '
        'Build/exec times are null when Bambu exposes only combined elapsed time.')
    p.add_argument('--board', required=True, choices=['xcu250', 'xcu280', 'xcu55c'])
    p.add_argument('--memory', required=True, choices=['hbm', 'ddr'])
    p.add_argument('--cases')
    p.add_argument('--case-file', type=Path)
    p.add_argument('--all-cases', action='store_true')
    p.add_argument('--config', type=Path)
    p.add_argument('--hw-ref')
    p.add_argument('--period-ns', type=float)
    p.add_argument('--jobs', default=os.environ.get('J') or '8')
    for name in ('tag', 'notes'):
        p.add_argument('--' + name, default='')
    for name in ('no-vcd', 'compress-vcd', 'dry-run', 'skip-pin-check', 'update-ledger'):
        p.add_argument('--' + name, action='store_true')
    p.add_argument('--store', type=Path, default=Path(os.environ.get('THESIS_STORE', '~/thesis-store')))
    p.add_argument('--work-root', type=Path, default=Path(os.environ.get('WORK_ROOT') or os.environ.get('TMPDIR') or '/tmp'))
    a = p.parse_args(argv)
    boards = {b['name']: b for b in json.loads((ROOT / 'boards.json').read_text())}
    if a.board not in boards or (a.board, a.memory) in [('xcu55c', 'ddr'), ('xcu250', 'hbm')]:
        p.error('Unsupported board/memory combination')
    if a.board == 'xcu280' and a.memory == 'ddr' and not a.config:
        p.error('xcu280 DDR requires explicit --config')
    if not re.fullmatch('[1-9][0-9]*', str(a.jobs)):
        p.error('--jobs/J must be a positive integer')
    a.jobs = int(a.jobs)
    if a.tag and not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,63}', a.tag):
        p.error('Invalid tag')
    if a.period_ns is not None and (not math.isfinite(a.period_ns) or a.period_ns <= 0):
        p.error('--period-ns must be positive and finite')
    if a.all_cases and a.cases:
        p.error('--all-cases conflicts with --cases')
    if a.no_vcd and a.compress_vcd:
        p.error('--compress-vcd requires VCD')
    from fpga.catalog import select
    cases = select()
    if a.case_file:
        try:
            custom = json.loads(a.case_file.read_text())
            if not isinstance(custom, list) or not custom:
                raise ValueError('Expected a nonempty JSON list')
            for c in custom:
                if not isinstance(c, dict) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*', c.get('name', '')):
                    raise ValueError('Invalid case name')
                source = (a.case_file.resolve().parent / c['source']).resolve()
                if not source.is_file() or not re.fullmatch('[A-Za-z_][A-Za-z0-9_]*', c['entry']):
                    raise ValueError('Invalid source/entry')
                if not isinstance(c['args'], dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in c['args'].items()):
                    raise ValueError('args must map parameter names to XML value strings')
                flags = c.get('flags', [])
                if not isinstance(flags, list) or not all(isinstance(f, str) for f in flags):
                    raise ValueError('flags must be strings')
                cases.append(dict(c, source=str(source), flags=flags, suite='custom'))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            p.error('Invalid --case-file: ' + str(exc))
    names = [c['name'] for c in cases]
    if len(set(names)) != len(names):
        p.error('Duplicate case names')
    if a.cases:
        wanted = a.cases.split(',')
        if len(set(wanted)) != len(wanted) or any(n not in names for n in wanted):
            p.error('Unknown or duplicate --cases')
        cases = [c for c in cases if c['name'] in wanted]
    for field in ('store', 'work_root'):
        path = getattr(a, field).expanduser().resolve()
        if path == ROOT or ROOT in path.parents:
            p.error('Store and scratch must be outside repository')
        setattr(a, field, path)
    if any(ch.isspace() for ch in str(a.work_root)):
        p.error('Bambu scratch path cannot contain whitespace')
    preset = boards[a.board]['default_ramulator_yaml']
    a.config = a.config.expanduser().resolve() if a.config else (
        Path(os.environ.get('BAMBU_HLS', '')) / 'share/panda/libmdpi/configs' / preset.split(':', 1)[1]
        if preset.startswith('installed:') else ROOT / preset)
    if not a.config.is_file():
        p.error('Configuration not found; supply --config or configure BAMBU_HLS')
    if b'!include' in a.config.read_bytes():
        p.error('Configuration must be self-contained (no !include)')
    return a, cases, boards[a.board]


def run_case(case, a, profile, work, config):
    from tools.execution import stage_case, launch, measure
    from tools.ramulator import runtime_env, verify_install
    from fpga.run import tool
    from fpga.provenance import verify_bambu
    bambu_receipt = verify_bambu(tool('bambu'), require_ramulator=True)
    library, receipt = verify_install(Path(os.environ['RAMULATOR2_DIR']), os.environ.get('RAMULATOR2_LIBDIR'))
    snapshot = work / 'snapshot'
    snapshot.mkdir()
    c = dict(case, flags=list(case['flags']))
    xml = ET.Element('function')
    if c['suite'] == 'calibration':
        values = {'data': '{' + ','.join(str(7*i+3) for i in range(513)) + '}', 'n': '513'}
        wrapper = work / 'probe.c'
        wrapper.write_text('#define main calibration_standalone_main\n#include "' + str(ROOT / c['members'][0]) + '"\n#undef main\n')
        c['flags'] = [f for f in c['flags'] if not f.startswith('@/')]
        c['flags'] += [str(wrapper), '--tb-param-size=data:2052']
    else:
        values = c['args']
        c['members'] = []
        shutil.copyfile(c['source'], snapshot / Path(c['source']).name)
        c['flags'] = ['--compiler=I386_CLANG13', '-m64', '-O2', '--generate-interface=INFER',
                      '--memory-allocation-policy=NO_BRAM', '--top-fname=' + c['entry'], c['source']] + c['flags']
    ET.SubElement(xml, 'testbench', **values)
    ET.ElementTree(xml).write(work / 'input.xml')
    c['flags'] += ['--generate-tb=' + str(work / 'input.xml'), '--simulate', '--simulator=VERILATOR', '--enable-ramulator']
    if not a.no_vcd:
        c['flags'].append('--generate-vcd')
    c['clock_period_ns'] = a.period_ns or c.get('clock_period_ns', profile['default_clock_ns'])
    previous = os.environ.pop('CLOCK_PERIOD_NS', None)
    try:
        argv, yaml = stage_case(c, snapshot, config, tool('bambu'), profile)
    finally:
        if previous is not None:
            os.environ['CLOCK_PERIOD_NS'] = previous
    env = runtime_env(dict(os.environ, RAMULATOR2_CONFIG=str(yaml), RAMULATOR_OVERRIDE_CHANNELS='0', J=str(a.jobs)), library)
    for key in ('CLOCK_PERIOD_NS', 'BAMBU_IPC_SIM_CMD', 'OUT_LVL'):
        env.pop(key, None)
    before = time.perf_counter()
    code = launch(argv, work, work / 'simulation.log', env, 3600)
    elapsed = time.perf_counter() - before
    with (work / 'simulation.log').open() as stream:
        reads, writes, completed, ticks, initialized, reported, mismatch = measure(stream)
    timing = ET.parse(work / 'output/bambu_results.xml').find('./timing/simulation')
    ok = code == 0 and timing is not None and timing.get('return_value') == '0' and initialized and not mismatch and reads == completed
    return dict(status='PASS' if ok else 'FAIL', core_cycles=sum(int(n.text) for n in timing.findall('run')) if timing is not None else '',
                drain_cycles='', dram_reads=reads, dram_writes=writes, wall_time_s=elapsed,
                build_time_s=None, exec_time_s=None, extra_json=json.dumps(dict(bambu=bambu_receipt, ramulator=receipt, argv=argv,
                    measurement='MDPI aggregate; ILA alignment unverified; drain not measured')))


def execute(a, cases, profile):
    started = time.perf_counter()
    now = datetime.now(timezone.utc)
    identity = '{}_{}_{}_cal{}'.format(now.strftime('%Y%m%d_%H%M%S'), a.board, a.memory, '-' + a.tag if a.tag else '')
    scratch = a.work_root / 'verilator' / identity
    entry = a.store / 'sim_runs' / identity
    print(json.dumps(dict(cases=[c['name'] for c in cases], has_vcd=not a.no_vcd, yaml=str(a.config),
        hw_ref_id=a.hw_ref, jobs=a.jobs, scratch_dir=str(scratch), store_entry=str(entry)), indent=2))
    if a.dry_run:
        return 0
    scratch.mkdir(parents=True, exist_ok=False)
    check = ['bash', str(ROOT / 'scripts/00_check_env.sh')]
    if not a.skip_pin_check:
        check += ['--require-sim', '--strict-pin']
    result = subprocess.run(check, cwd=ROOT, stdout=subprocess.PIPE, text=True)
    (scratch / 'env_check.json').write_text(result.stdout)
    if result.returncode:
        raise ValueError('Environment check failed: ' + str(scratch / 'env_check.json'))
    evidence = json.loads(result.stdout)
    entry.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(scratch / 'env_check.json', entry / 'env_check.json')
    shutil.copyfile(a.config, entry / 'ramulator_config.yaml')
    phases, rows = {}, []
    for case in cases:
        work = scratch / case['name']
        work.mkdir()
        before = time.perf_counter()
        try:
            row = run_case(case, a, profile, work, entry / 'ramulator_config.yaml')
        except (OSError, ValueError, KeyError, ET.ParseError) as exc:
            row = dict(status='FAIL', extra_json=json.dumps({'error': str(exc)}))
        phases[case['name']] = time.perf_counter() - before
        row = dict(dict.fromkeys(METRICS, ''), **row)
        row['case_name'] = case['name']
        waves = sorted(work.rglob('*.vcd')) if not a.no_vcd else []
        if not a.no_vcd and not waves:
            row['status'] = 'FAIL'
        write_json(entry / 'cases' / case['name'] / 'metrics.json', row)
        for i, wave in enumerate(waves):
            target = entry / 'waveforms' / (case['name'] + (('-' + str(i)) if i else '') + '.vcd')
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(wave, target)
            if a.compress_vcd and shutil.which('zstd'):
                subprocess.run(['zstd', '--rm', str(target)], check=True)
        for path in work.rglob('*'):
            if path.is_file() and 'obj_dir' not in path.relative_to(work).parts and path.suffix in ('.log', '.json'):
                target = entry / 'cases' / case['name'] / path.relative_to(work)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        rows.append(row)
    write_table(entry / 'case_metrics.tsv', METRICS, rows, '\t')
    write_table(entry / 'summary.csv', METRICS, rows)
    tools = evidence.get('tools', {})
    write_json(entry / 'manifest.json', dict(sim_run_id=identity, date_utc=now.isoformat(), sim_kind='calibration',
        board=a.board, memory=a.memory, code_commit=evidence.get('repo', {}).get('commit'),
        bambu_rev=tools.get('bambu', {}).get('revision'), ramulator_rev=tools.get('ramulator2', {}).get('revision'),
        verilator_ver=tools.get('verilator', {}).get('version'), yaml_config='ramulator_config.yaml', hw_ref_id=a.hw_ref,
        has_vcd=not a.no_vcd, cases_passed=sum(r['status'] == 'PASS' for r in rows), cases_total=len(rows),
        local_state='full_local', notes=a.notes, period_ns=a.period_ns, pin_check_skipped=a.skip_pin_check,
        timing=dict(total_time_s=time.perf_counter()-started, build_time_s=None, exec_time_s=None, jobs=a.jobs, phases_s=phases)))
    command = [sys.executable, '-B', str(ROOT / 'scripts/catalog.py'), 'register', str(entry), '--kind', 'sim_runs', '--store', str(a.store)]
    if not a.update_ledger:
        command.append('--no-ledger')
    code = subprocess.run(command, cwd=ROOT).returncode
    return int(bool(code) or any(r['status'] != 'PASS' for r in rows))


def main(argv=None):
    try:
        return execute(*arguments(argv))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
