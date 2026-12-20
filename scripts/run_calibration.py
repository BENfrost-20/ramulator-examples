#!/usr/bin/env python3
"""Run calibration-only MDPI simulations; cycles are not automatically ILA-aligned."""
import argparse
from datetime import datetime, timezone
import hashlib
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
    p.add_argument('--mode', choices=['bambu-mdpi', 'kernel-verilator'], default='bambu-mdpi')
    p.add_argument('--prepared', type=Path, help='Exact prepared full-accelerator RTL directory')
    p.add_argument('--bridge-latency-cycles', type=int, default=0,
                   help='Explicit additional AXI response delay; kernel-verilator only')
    p.add_argument('--cases')
    inputs = p.add_mutually_exclusive_group()
    inputs.add_argument('--case-file', type=Path)
    inputs.add_argument('--matrix', type=Path,
                        help='Canonical matrix replaces defaults; --cases filters case_name')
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
    p.add_argument("--detach", action="store_true")
    p.add_argument("--session")
    a = p.parse_args(argv)
    if a.bridge_latency_cycles < 0:
        p.error('--bridge-latency-cycles must be non-negative')
    if a.mode == 'bambu-mdpi' and (a.prepared or a.bridge_latency_cycles):
        p.error('--prepared/--bridge-latency-cycles require --mode kernel-verilator')
    prepared_info = None
    if a.mode == 'kernel-verilator':
        if not a.prepared or a.case_file:
            p.error('kernel-verilator requires --prepared and does not accept --case-file')
        from scripts.export_vcs_kernel import inspect_prepared
        try:
            a.prepared = a.prepared.expanduser().resolve()
            prepared_info = inspect_prepared(a.prepared)
        except (OSError, ValueError) as exc:
            p.error('Invalid prepared RTL: ' + str(exc))
        if not a.matrix:
            a.matrix = ROOT / 'scripts/matrices/calibration_matrix.json'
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
    if a.matrix:
        try:
            cases = load_matrix(a.matrix, a.board, a.memory)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            p.error('Invalid --matrix: ' + str(exc))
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
    if prepared_info:
        compatible = [c for c in cases if c.get('kernel') == prepared_info['kernel']]
        if not compatible or (a.cases and len(compatible) != len(cases)):
            p.error('Selected cases do not match prepared RTL kernel')
        cases = compatible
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


def load_matrix(path, board, memory):
    """Validate the host contract before creating any run artifacts."""
    from fpga.catalog import registry
    matrix = json.loads(path.read_text())
    if not isinstance(matrix, dict):
        raise ValueError('Expected matrix object')
    valid_targets = {'xcu55c/hbm', 'xcu280/hbm', 'xcu280/ddr', 'xcu250/ddr'}
    targets = matrix['supported_targets']
    if (not isinstance(targets, list) or not targets or
            any(not isinstance(t, str) or t not in valid_targets for t in targets) or
            len(set(targets)) != len(targets)):
        raise ValueError('Invalid supported_targets')
    if board + '/' + memory not in targets:
        raise ValueError('Unsupported matrix board/memory combination')
    if not isinstance(matrix['matrix_id'], str) or not matrix['matrix_id']:
        raise ValueError('Missing matrix_id')
    if not isinstance(matrix['description'], str):
        raise ValueError('Missing description')
    if not isinstance(matrix['cases'], list) or not matrix['cases']:
        raise ValueError('Expected nonempty cases')
    recipes, result = registry(), []
    for item in matrix['cases']:
        if not isinstance(item, dict):
            raise ValueError('Expected case object')
        name, kernel, params = item['case_name'], item['kernel'], item['parameters']
        if not isinstance(name, str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*', name):
            raise ValueError('Invalid case_name')
        if kernel not in ('memory_probe_single', 'memory_benchmark'):
            raise ValueError('Unsupported matrix kernel')
        keys = {'n'} if kernel == 'memory_probe_single' else {'mode', 'words', 'operations', 'stride', 'seed'}
        if not isinstance(params, dict) or set(params) != keys or any(
                type(v) is not int or not 0 <= v <= 0xffffffff for v in params.values()):
            raise ValueError('Invalid parameter map')
        if kernel == 'memory_probe_single':
            expected = dict(kind='linear_u32', multiplier=7, offset=3)
            if params['n'] != 513:
                raise ValueError('Probe must retain reference n=513')
        else:
            w, op, stride, mode = (params[k] for k in ('words', 'operations', 'stride', 'mode'))
            if (w < 4 or w > 262144 or w & (w-1) or not 1 <= op <= 16384 or
                    mode > 6 or stride >= (w//2 if mode == 5 else w)):
                raise ValueError('Parameters outside HACC host limits')
            expected = dict(kind='hacc_xorshift32_v1', discard_prefix_words=16,
                            guard_words=64, guard_value=0xa5a5a5a5, byte_order='little')
        if item['buffer_init'] != expected:
            raise ValueError('Unsupported buffer initialization contract')
        result.append(dict(recipes[kernel], name=name, kernel=kernel, parameters=params,
                           buffer_init=expected, matrix_id=matrix['matrix_id']))
    if len({c['name'] for c in result}) != len(result):
        raise ValueError('Duplicate case_name')
    return result


def select_matrix_cases(cases, kernel, requested=None):
    """Never silently drop explicitly requested cases of a different kernel."""
    selected = [c for c in cases if c['kernel'] == kernel]
    if requested is not None:
        wanted = requested.split(',')
        compatible = {c['name'] for c in selected}
        if len(set(wanted)) != len(wanted) or any(n not in compatible for n in wanted):
            raise ValueError('Unknown, duplicate or bundle-incompatible --cases')
        selected = [c for c in selected if c['name'] in wanted]
    if not selected:
        raise ValueError('Matrix has no cases for bundle kernel: ' + kernel)
    return selected


def benchmark_testbench(case, work):
    """Reuse the exact host initializer and independent checksum/memory oracle."""
    params = case['parameters']
    directory = ROOT / 'fpga/calibration/benchmark'
    for name in ('memory_benchmark.c', 'memory_benchmark.h', 'oracle.h'):
        shutil.copyfile(directory / name, work / name)
    args = ', '.join(str(params[k]) + 'u' for k in ('words', 'operations', 'stride', 'seed', 'mode'))
    words = params['words']
    wrapper = work / 'benchmark_tb.c'
    wrapper.write_text(
        '#include <stdlib.h>\n#include <string.h>\n#include "memory_benchmark.h"\n'
        '#include "oracle.h"\n#ifdef __BAMBU_SIM__\n#include <mdpi/mdpi_user.h>\n#endif\n'
        'int main(void) {\n'
        '  uint32_t input[' + str(words + 32) + '], actual[' + str(words + 128) + '], expected[' + str(words + 128) + '];\n'
        '  init_buffer(input, ' + str(words) + 'u, ' + str(params['seed']) + 'u, ' + str(params['mode']) + 'u);\n'
        '  for (unsigned i=0; i<' + str(words + 128) + '; ++i) actual[i]=0xa5a5a5a5u;\n'
        '  memcpy(actual+64, input+GUARD_WORDS, ' + str(words * 4) + ');\n'
        '  memcpy(expected, actual, sizeof(actual));\n'
        '  uint32_t wanted=oracle(expected+64, ' + args + ');\n'
        '#ifdef __BAMBU_SIM__\n  m_param_alloc(0, ' + str(words * 4 + 256) + ');\n#endif\n'
        '  uint32_t observed=memory_benchmark(actual+64, ' + args + ');\n'
        '  if (observed!=wanted || memcmp(actual, expected, sizeof(actual))) abort();\n'
        '  return 0;\n}\n')
    return wrapper


def benchmark_values(params):
    """Serialize precisely the useful words selected by the hardware host."""
    state, samples = params['seed'], []
    for i in range(params['words'] + 33):
        state ^= (state << 13) & 0xffffffff
        state ^= state >> 17
        state ^= (state << 5) & 0xffffffff
        samples.append(state)
    words = params['words']
    data = samples[16:16 + words]
    if params['mode'] == 1:
        step = (samples[-1] & (words - 1)) | 1
        data = [(i + step) % words for i in range(words)]
    return dict({k: str(v) for k, v in params.items()},
                data='{' + ','.join(map(str, data)) + '}')


def simulation_bambu():
    """Verify the simulation pin and fingerprint the installed binary and MDPI."""
    from tools.golden import tool_identity
    from tools.ramulator import require_mdpi_driver
    prefix = os.environ.get('BAMBU_HLS')
    binary = str(Path(prefix) / 'bin/bambu') if prefix else shutil.which('bambu')
    if not binary:
        raise ValueError('Set BAMBU_HLS or install the pinned Bambu in PATH')
    binary = str(Path(binary).resolve())
    result = subprocess.run([binary, '--version'], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=20)
    identity = tool_identity(binary, dict(exit_code=result.returncode, output=result.stdout))
    pin = json.loads((ROOT / 'fpga/toolchain.json').read_text())['bambu']
    revision = identity['commit'] if identity else ''
    if not re.fullmatch('[0-9a-f]{7,40}', revision) or not pin['revision'].startswith(revision):
        raise ValueError('Bambu simulation revision does not match the pinned Ferrandi revision')
    if pin.get('binary_sha256') and pin['binary_sha256'] != identity['binary_sha256']:
        raise ValueError('Bambu simulation binary SHA256 does not match pin')
    require_mdpi_driver(prefix or Path(binary).parent.parent)
    return binary, dict(identity, binary=binary, revision=pin['revision'],
                        repository=pin['repository'], version=result.stdout,
                        evidence='pinned simulation banner and installed binary/MDPI hashes')


def run_case(case, a, profile, work, config):
    from tools.execution import stage_case, launch, measure
    from tools.ramulator import runtime_env, verify_install
    bambu, bambu_receipt = simulation_bambu()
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
    elif c['suite'] == 'calibration_benchmark':
        wrapper = benchmark_testbench(c, work)
        c['members'] = []
        c['flags'] = [f for f in c['flags'] if not f.startswith('@/')] + [str(work / 'memory_benchmark.c')]
        values = benchmark_values(c['parameters'])
    else:
        values = c['args']
        c['members'] = []
        shutil.copyfile(c['source'], snapshot / Path(c['source']).name)
        c['flags'] = ['--compiler=I386_CLANG13', '-m64', '-O2', '--generate-interface=INFER',
                      '--memory-allocation-policy=NO_BRAM', '--top-fname=' + c['entry'], c['source']] + c['flags']
    if values is not None:
        ET.SubElement(xml, 'testbench', **values)
        ET.ElementTree(xml).write(work / 'input.xml')
    testbench = wrapper if c['suite'] == 'calibration_benchmark' else work / 'input.xml'
    # Match the smoke runner: fix the XML location and enable MDPI evidence logging.
    c['flags'] += ['--generate-tb=' + str(testbench),
                   '--simulate', '--simulator=VERILATOR', '--enable-ramulator',
                   '--output-directory=output', '-v5']
    if not a.no_vcd:
        c['flags'].append('--generate-vcd')
    c['clock_period_ns'] = a.period_ns or c.get('clock_period_ns', profile['default_clock_ns'])
    previous = os.environ.pop('CLOCK_PERIOD_NS', None)
    try:
        argv, yaml = stage_case(c, snapshot, config, bambu, profile)
    finally:
        if previous is not None:
            os.environ['CLOCK_PERIOD_NS'] = previous
    env = runtime_env(dict(os.environ, RAMULATOR2_CONFIG=str(yaml), RAMULATOR_OVERRIDE_CHANNELS='0', J=str(a.jobs)), library)
    for key in ('CLOCK_PERIOD_NS', 'BAMBU_IPC_SIM_CMD', 'OUT_LVL'):
        env.pop(key, None)
    before = time.perf_counter()
    code = launch(argv, work, work / 'simulation.log', env, 3600)
    elapsed = time.perf_counter() - before
    log_text = (work / 'simulation.log').read_text()
    reads, writes, completed, ticks, initialized, reported, mismatch = measure(log_text.splitlines())
    # MDPI report() is verbosity-gated; require positive evidence, not exit code alone.
    counters = re.search(r'\[MDPI-MEMORY\].*DRAM_TICKS=(\d+),READS=(\d+),COMPLETED=(\d+),WRITES=(\d+)',
                         log_text)
    evidence_errors = []
    if not initialized:
        evidence_errors.append('Missing Ramulator2 initialization evidence')
    if not counters:
        evidence_errors.append('Missing valid [MDPI-MEMORY] counters')
    timing = ET.parse(work / 'output/bambu_results.xml').find('./timing/simulation')
    runs = [n.text or '' for n in timing.findall('run')] if timing is not None else []
    cycles = sum(map(int, runs)) if runs and all(re.fullmatch('[0-9]+', n) for n in runs) else ''
    ok = (code == 0 and timing is not None and timing.get('return_value') == '0' and
          not evidence_errors and not mismatch and reads == completed and bool(cycles) and
          (reported is None or reported == str(yaml)))
    sources = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
               for p in work.iterdir() if p.suffix in ('.c', '.h', '.xml')}
    return dict(status='PASS' if ok else 'FAIL', core_cycles=cycles,
                drain_cycles='', dram_reads=reads, dram_writes=writes, wall_time_s=elapsed,
                build_time_s=None, exec_time_s=None, extra_json=json.dumps(dict(bambu=bambu_receipt, ramulator=receipt, argv=argv,
                    ramulator_evidence_errors=evidence_errors,
                    timing_method='opaque_bambu_launch', build_reuse='per_case', matrix_id=c.get('matrix_id'),
                    parameters=c.get('parameters'), buffer_init=c.get('buffer_init'),
                    source_sha256=sources, functional_check='Bambu testbench return plus memory comparison',
                    measurement='MDPI aggregate; ILA alignment unverified; drain not measured')))


def execute(a, cases, profile):
    if a.mode == 'kernel-verilator':
        from scripts.kernel_verilator import execute as execute_kernel
        return execute_kernel(a, cases, profile)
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
            row = dict(status='FAIL', build_time_s=None, exec_time_s=None,
                       wall_time_s=time.perf_counter() - before, extra_json=json.dumps({'error': str(exc)}))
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
            if path.is_file() and 'obj_dir' not in path.relative_to(work).parts and path.suffix in ('.log', '.json', '.xml', '.c', '.h'):
                target = entry / 'cases' / case['name'] / path.relative_to(work)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        rows.append(row)
    write_table(entry / 'case_metrics.tsv', METRICS, rows, '\t')
    write_table(entry / 'summary.csv', METRICS, rows)
    tools = evidence.get('tools', {})
    if a.matrix:
        shutil.copyfile(a.matrix, entry / 'matrix.json')
    write_json(entry / 'manifest.json', dict(sim_run_id=identity, date_utc=now.isoformat(), sim_kind='calibration',
        matrix_id=cases[0].get('matrix_id'), build_reuse='per_case', timing_method='opaque_bambu_launch',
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
        parsed = arguments(argv)
        a = parsed[0]
        if a.detach and not a.dry_run:
            sys.path.insert(0, str(ROOT / 'scripts'))
            from scripts.detached import launch
            return launch(ROOT, '03_run_calibration.sh', argv, a.work_root,
                          a.session or 'run_calibration-' + str(os.getpid()))
        return execute(*parsed)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
