"""Build once and run full prepared accelerator RTL against verified Ramulator2."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time

from scripts.export_vcs_kernel import inspect_prepared
from scripts.run_hls import METRICS, write_json, write_table

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = Path(__file__).resolve().parent / 'verilator_ramulator'
MEASUREMENT = ('Full prepared fpga_kernel RTL; direct 32-bit AXI4 slave backed by Ramulator2; '
               'canonical directional calibrated transport; no Vitis shell or vendor memory RTL; '
               'AR/AW counters observed at accelerator boundary; DRAM counters count accepted beat requests; '
               'writes acknowledge Ramulator enqueue, not physical persistence')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def period(a, cases):
    metadata = a.prepared.parent / 'manifest.json'
    data = json.loads(metadata.read_text()) if metadata.is_file() else {}
    value = a.period_ns if a.period_ns is not None else data.get('generation', {}).get('period_ns')
    value = value if value is not None else cases[0].get('clock_period_ns', 10)
    if not 0 < float(value) < float('inf'):
        raise ValueError('Prepared RTL period must be positive and finite')
    return float(value), data


def build_command(a, info, build, library, prefix, executable='verilator'):
    sources = [build / 'rtl' / Path(p).relative_to(a.prepared) for p in info['sources']]
    flags = ['-std=c++17', '-O2', '-I' + str(build / 'include'),
             '-I' + str(TEMPLATES), '-I' + str(prefix / 'include')]
    # Use the YAML implementation shipped with these headers, not a system ABI.
    yaml = next((p for p in (library.parent / 'libyaml-cpp.a', library.parent / 'libyaml-cpp.so',
                             library.parent / 'libyaml-cpp.dylib') if p.is_file()), None)
    libraries = [str(library), str(yaml) if yaml else '-lyaml-cpp', '-Wl,-rpath,' + str(library.parent)]
    command = [executable, '--cc', '--exe', '--build', '--assert',
               '--top-module', 'fpga_kernel', '--timescale', '1ns/1fs', '-Wno-fatal',
               '-j', str(a.jobs), '--Mdir', str(build / 'obj_dir'),
               '-I' + str(build / 'rtl'), '-CFLAGS', shlex.join(flags),
               '-LDFLAGS', shlex.join(libraries),
               '-o', 'kernel-sim']
    if not a.no_vcd:
        command.append('--trace')
    return command + [str(p) for p in sources] + [str(TEMPLATES / 'main.cpp')]


def generate_headers(build):
    from fpga.prepare import ABI, BENCHMARK_REGISTERS
    values = dict(ABI['registers'], **ABI['status'], **BENCHMARK_REGISTERS)
    include = build / 'include'
    include.mkdir()
    (include / 'abi.hpp').write_text('#pragma once\nnamespace abi {\n' + ''.join(
        'constexpr unsigned {} = {};\n'.format(k, v) for k, v in values.items()) + '}\n')
    for name in ('oracle.h', 'memory_benchmark.h'):
        shutil.copyfile(ROOT / 'fpga/calibration/benchmark' / name, include / name)


def validate_result(result):
    if (result.get('status') != 'PASS' or result.get('functional_status') != 'pass'
            or result.get('core_cycles', 0) <= 0
            or result.get('drain_cycles', -1) < result['core_cycles']
            or result.get('dram_ticks', 0) <= 0):
        raise ValueError('Missing successful RTL/Ramulator/functional completion evidence')
    for key in ('axi_reads', 'axi_writes', 'dram_reads', 'dram_writes', 'checksum'):
        if type(result.get(key)) is not int or result[key] < 0:
            raise ValueError('Missing valid simulator counter: ' + key)


def execute(a, cases, profile):
    from tools.execution import launch
    from tools.ramulator import runtime_env, verify_install
    started = time.monotonic()
    now = datetime.now(timezone.utc)
    ident = now.strftime('%Y%m%d_%H%M%S_%f') + '_' + a.board + '_' + a.memory + '_kernel-verilator'
    if a.tag:
        ident += '-' + a.tag
    scratch = a.work_root / 'verilator' / ident
    entry = a.store / 'sim_runs' / ident
    build = scratch / 'build'
    info = inspect_prepared(a.prepared)
    ns, prepared_metadata = period(a, cases)
    hashes = {str(Path(p).relative_to(a.prepared)): sha(p) for p in info['sources'] + info.get('headers', [])}
    prefix = Path(os.environ.get('RAMULATOR2_DIR') or '$RAMULATOR2_DIR').expanduser().resolve()
    calibration = a.resolved_calibration
    provenance = dict(profile_memory=a.profile_memory, yaml_config='ramulator.yaml', yaml_sha256=sha(a.config),
                      calibration_xml='calibration.xml', calibration_sha256=sha(a.calibration),
                      calibration_identity=calibration['calibration_identity'], delay_ns=calibration['delay_ns'],
                      requested_delay_fs=calibration['delay_fs'])
    plan = dict(provenance, prepared=str(a.prepared), prepared_rtl_sha256=hashes,
                period_ns=ns,
                cases=[c['name'] for c in cases], build_reuse='once_per_run',
                scratch_dir=str(scratch), store_entry=str(entry), yaml=str(a.config),
                command=build_command(a, info, build, prefix / 'lib/libramulator.so', prefix))
    print(json.dumps(plan, indent=2))
    if a.dry_run:
        return 0
    build.mkdir(parents=True, exist_ok=False)
    entry.mkdir(parents=True, exist_ok=False)
    write_json(entry / 'plan.json', plan)
    write_json(entry / 'prepared_manifest.json', prepared_metadata)
    shutil.copyfile(a.config, entry / 'ramulator.yaml')
    shutil.copyfile(a.calibration, entry / 'calibration.xml')
    if a.matrix:
        shutil.copyfile(a.matrix, entry / 'matrix.json')
    rows, receipt, versions, command = [], {}, {}, []
    build_time, error = None, None
    env = os.environ.copy()
    try:
        library, receipt = verify_install(prefix, os.environ.get('RAMULATOR2_LIBDIR'))
        env = runtime_env(dict(env, RAMULATOR2_CONFIG=str(entry / 'ramulator.yaml'),
                               RAMULATOR_OVERRIDE_CHANNELS='0'), library)
        executable = shutil.which('verilator')
        if not executable:
            raise ValueError('Verilator is not installed')
        versions = dict(path=str(Path(executable).resolve()), binary_sha256=sha(Path(executable).resolve()),
                        version=subprocess.check_output([executable, '--version'], text=True).strip())
        for p in info['sources'] + info.get('headers', []):
            target = build / 'rtl' / Path(p).relative_to(a.prepared)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, target)
            if sha(target) != hashes[str(Path(p).relative_to(a.prepared))]:
                raise ValueError('Prepared RTL changed during snapshot')
        generate_headers(build)
        command = build_command(a, info, build, library, prefix, executable)
        before = time.monotonic()
        code = launch(command, build, entry / 'build.log', env, 600)
        build_time = time.monotonic() - before
        if code is None or code != 0:
            raise ValueError('Verilator build failed; see build.log')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        error = str(exc)
    for case in cases:
        work = scratch / case['name']
        work.mkdir()
        config = dict(kernel=info['kernel'], parameters=case['parameters'], period_ns=ns,
                      delay_fs=calibration['delay_fs'], expected_dram_period_fs=calibration['clocks_period_fs'].get('dram',0),
                      max_cycles=200000000, trace=not a.no_vcd)
        write_json(work / 'case.json', config)
        write_json(entry / 'cases' / case['name'] / 'case.json', config)
        case_error, result, elapsed = error, {}, 0.0
        before = time.monotonic()
        if not case_error:
            try:
                code = launch([str(build / 'obj_dir/kernel-sim'), str(work / 'case.json')],
                              work, entry / 'cases' / case['name'] / 'simulation.log', env, 300)
                elapsed = time.monotonic() - before
                if code is None or code != 0:
                    raise ValueError('Simulator failed or timed out; see simulation.log')
                result = json.loads((work / 'result.json').read_text())
                validate_result(result)
                from scripts.calibration_profile import resolved_delays
                result['resolved_delay_cycles_or_fs'] = resolved_delays(calibration, result['dram_period_fs'])
                shutil.copyfile(work / 'result.json', entry / 'cases' / case['name'] / 'result.json')
                if not a.no_vcd:
                    wave = work / 'kernel.vcd'
                    if not wave.is_file():
                        raise ValueError('Requested VCD was not generated')
                    target = entry / 'waveforms' / (case['name'] + '.vcd')
                    target.parent.mkdir(exist_ok=True)
                    shutil.copyfile(wave, target)
                    if a.compress_vcd and shutil.which('zstd'):
                        subprocess.run(['zstd', '--rm', str(target)], check=True)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                elapsed = time.monotonic() - before
                case_error = str(exc)
        extra = dict(provenance, **result)
        extra.update(error=case_error, parameters=case['parameters'], buffer_init=case['buffer_init'],
                     ramulator=receipt, verilator=versions, prepared_rtl_sha256=hashes,
                     measurement=MEASUREMENT,
                     timing_method='full_kernel_axi_ramulator', build_reuse='once_per_run',
                     shared_build_time_s=build_time)
        row = dict.fromkeys(METRICS, '')
        row.update(case_name=case['name'], status='FAIL' if case_error else 'PASS',
                   core_cycles=result.get('core_cycles', ''), drain_cycles=result.get('drain_cycles', ''),
                   dram_reads=result.get('dram_reads', ''), dram_writes=result.get('dram_writes', ''),
                   wall_time_s=elapsed, build_time_s=build_time, exec_time_s=elapsed,
                   extra_json=json.dumps(extra))
        rows.append(row)
        write_json(entry / 'cases' / case['name'] / 'metrics.json', row)
    write_table(entry / 'case_metrics.tsv', METRICS, rows, '\t')
    write_table(entry / 'summary.csv', METRICS, rows)
    git = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True)
    manifest = dict(sim_run_id=ident, date_utc=now.isoformat(), sim_kind='calibration',
                    board=a.board, memory=a.memory, cases_total=len(rows),
                    cases_passed=sum(r['status'] == 'PASS' for r in rows),
                    code_commit=git.stdout.strip() if git.returncode == 0 else None,
                    prepared_rtl_sha256=hashes, prepared=str(a.prepared), ramulator=receipt,
                    ramulator_rev=receipt.get('revision'), verilator=versions,
                    verilator_ver=versions.get('version'),
                    period_ns=ns,
                    matrix_id=cases[0].get('matrix_id'), hw_ref_id=a.hw_ref,
                    build_reuse='once_per_run', timing_method='full_kernel_axi_ramulator',
                    build_command=command, measurement=MEASUREMENT, has_vcd=not a.no_vcd,
                    notes=a.notes, local_state='full_local', error=error,
                    timing=dict(total_time_s=time.monotonic()-started, build_time_s=build_time,
                                exec_time_s=sum(r['exec_time_s'] for r in rows), jobs=a.jobs,
                                phases_s={r['case_name']: r['exec_time_s'] for r in rows}))
    manifest.update(provenance)
    manifest['resolved_delay_cycles_or_fs'] = {r['case_name']: json.loads(r['extra_json']).get('resolved_delay_cycles_or_fs') for r in rows}
    write_json(entry / 'manifest.json', manifest)
    register = [sys.executable, '-B', str(ROOT / 'scripts/catalog.py'), 'register', str(entry),
                '--kind', 'sim_runs', '--store', str(a.store)]
    if not a.update_ledger:
        register.append('--no-ledger')
    code = subprocess.run(register, cwd=ROOT).returncode
    print('Simulation entry: ' + str(entry))
    return int(bool(code) or any(row['status'] != 'PASS' for row in rows))
