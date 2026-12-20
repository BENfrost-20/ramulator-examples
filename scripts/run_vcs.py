#!/usr/bin/env python3
"""Run vendor-owned VCS exports, retaining only compact external evidence."""
import argparse
import csv
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import export_vcs_kernel as exporter


def external(path):
    path = Path(path).expanduser().resolve()
    if path == ROOT or ROOT in path.parents:
        raise ValueError('Store, scratch and simlib must be outside the repository')
    return path


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--board', required=True)
    p.add_argument('--memory', required=True)
    p.add_argument('--case')
    p.add_argument('--matrix')
    p.add_argument('--cases', help='Comma-separated canonical matrix case names')
    p.add_argument('--kernel', choices=['memory_benchmark', 'memory_probe_single'],
                   help='Kernel implemented by a plusargs-compatible export')
    p.add_argument('--mode', choices=['hbm-reference', 'export-dir', 'kernel-export'])
    for key in ('prepared', 'profile', 'ddr-xci', 'export-dir', 'simlib', 'vivado', 'vcs-bin', 'hw-ref', 'session', 'tag', 'notes', 'store', 'work-root'):
        p.add_argument('--' + key)
    for key in ('compile-simlib', 'vcd', 'detach', 'dry-run', 'skip-pin-check', 'update-ledger'):
        p.add_argument('--' + key, action='store_true')
    p.add_argument('--timeout', type=float, default=3600)
    p.add_argument('--jobs', type=int, default=int(os.environ.get('J', '8')))
    return p


def resolve(a):
    a.target_profile, a.profile_path = exporter.load_profile(a.board, a.memory, a.profile)
    a.mode = a.mode or ('kernel-export' if a.prepared else
                        'export-dir' if a.export_dir else 'hbm-reference')
    if a.prepared and a.mode != 'kernel-export':
        raise ValueError('--prepared requires --mode kernel-export')
    if a.mode == 'kernel-export':
        if not a.prepared or a.export_dir:
            raise ValueError('kernel-export requires --prepared and does not accept --export-dir')
        prepared = Path(a.prepared).expanduser().resolve()
        if prepared.is_file():
            with tempfile.TemporaryDirectory() as temp:
                info = exporter.inspect_prepared(exporter.unpack_prepared(prepared, Path(temp) / 'prepared'))
        else:
            info = exporter.inspect_prepared(prepared)
        if a.kernel and a.kernel != info['kernel']:
            raise ValueError('--kernel differs from prepared RTL')
        a.kernel = info['kernel']
        a.case = a.case or (None if a.matrix else a.kernel)
        if a.ddr_xci:
            exporter.validate_ddr_xci(a.ddr_xci, a.target_profile)
    elif a.ddr_xci:
        raise ValueError('--ddr-xci requires kernel-export')
    a.selected_cases = select_cases(a)
    a.case = a.case or (a.selected_cases[0]['case_name'] if len(a.selected_cases) == 1 else 'matrix')
    for value in (a.case, a.tag or 'untagged', a.session or 'vcs'):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', value):
            raise ValueError('Case, tag and session must be safe filename labels')
    if a.jobs < 1 or not 0 < a.timeout <= 86400:
        raise ValueError('Invalid jobs or timeout')
    if a.mode == 'hbm-reference' and (a.board, a.memory) != ('xcu55c', 'hbm'):
        raise ValueError('HBM reference requires xcu55c/hbm')
    if a.mode == 'export-dir' and not a.export_dir:
        raise ValueError('--export-dir is required')
    a.store = external(a.store or os.environ.get('THESIS_STORE', '~/thesis-store'))
    a.work_root = external(a.work_root or os.environ.get('WORK_ROOT') or os.environ.get('TMPDIR') or tempfile.gettempdir())
    lib = a.simlib or os.environ.get('VCS_SIMLIB_DIR')
    if not lib:
        raise ValueError('--simlib or VCS_SIMLIB_DIR is required')
    a.simlib = external(lib)
    if not a.compile_simlib and not (a.simlib / 'synopsys_sim.setup').is_file():
        raise ValueError('Missing synopsys_sim.setup in --simlib')
    a.vivado = a.vivado or os.environ.get('VCS_VIVADO') or os.environ.get('FPGA_VIVADO') or 'vivado'
    a.vcs_bin = a.vcs_bin or os.environ.get('FPGA_VCS') or (str(Path(os.environ['VCS_HOME']) / 'bin')
                 if os.environ.get('VCS_HOME') else str(Path(shutil.which('vcs') or 'vcs').parent))
    stamp = datetime.datetime.now(datetime.timezone.utc)
    ident = stamp.strftime('%Y%m%d_%H%M%S') + '_%s_%s_vcs_%s' % (a.board, a.memory, a.case)
    if a.tag:
        ident += '-' + a.tag
    scratch = a.work_root / 'vcs' / ident
    entry = a.store / 'vendor_sims' / ident
    if (a.store == a.work_root or a.store in a.work_root.parents
            or a.work_root in a.store.parents):
        raise ValueError('Store and work root must not overlap')
    source = Path(a.export_dir).expanduser().resolve() if a.export_dir else None
    if source and (source / 'vcs').is_dir():
        source = source / 'vcs'
    commands = []
    if a.mode == 'kernel-export':
        commands = [(phase, ['bash', name]) for phase, name in
                    zip(('compile', 'elaborate', 'simulate'), ('compile.sh', 'elaborate.sh', 'simulate.sh'))]
    if source:
        split = ['compile.sh', 'elaborate.sh', 'simulate.sh']
        if all((source / name).is_file() for name in split):
            commands = list(zip(['compile', 'elaborate', 'simulate'], [['bash', name] for name in split]))
        else:
            scripts = sorted(source.glob('*.sh'))
            if len(scripts) != 1:
                raise ValueError('Expected compile/elaborate/simulate.sh or one opaque exported launcher')
            commands = [('opaque', ['bash', scripts[0].name])]
        if a.selected_cases and [phase for phase, _ in commands] != ['compile', 'elaborate', 'simulate']:
            raise ValueError('Matrix execution requires split compile/elaborate/simulate.sh exports')
    return stamp, ident, scratch, entry, source, commands


def select_cases(a):
    """Select canonical cases before creating any run artifacts."""
    if not a.matrix:
        if a.cases or (a.kernel and not a.prepared):
            raise ValueError('--cases and --kernel require --matrix')
        if not a.case:
            raise ValueError('--case or --matrix is required')
        return [dict(case_name=a.case, kernel=a.kernel, parameters={})] if a.prepared else []
    matrix = json.loads(Path(a.matrix).expanduser().read_text())
    if a.board + '/' + a.memory not in matrix['supported_targets']:
        raise ValueError('Target not supported by matrix')
    cases = matrix['cases']
    names = [row['case_name'] for row in cases]
    if len(set(names)) != len(names):
        raise ValueError('Duplicate matrix case names')
    kernel = a.kernel
    requested = a.cases.split(',') if a.cases else ([a.case] if a.case else [])
    if a.case and a.cases:
        raise ValueError('Use --case or --cases, not both')
    if requested:
        if len(set(requested)) != len(requested) or any(name not in names for name in requested):
            raise ValueError('Unknown or duplicate matrix cases')
        kernels = {row['kernel'] for row in cases if row['case_name'] in requested}
        if len(kernels) != 1:
            raise ValueError('One export can execute only one kernel')
        selected_kernel = next(iter(kernels))
        if kernel and kernel != selected_kernel:
            raise ValueError('Selected cases do not match --kernel')
        kernel = selected_kernel
    if kernel not in ('memory_benchmark', 'memory_probe_single'):
        raise ValueError('--kernel is required when the matrix contains multiple kernels')
    selected = [row for row in cases if row['kernel'] == kernel and
                (not requested or row['case_name'] in requested)]
    if not selected:
        raise ValueError('No matching matrix cases')
    for row in selected:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', row['case_name']):
            raise ValueError('Unsafe matrix case name')
        if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 0xffffffff
               for v in row['parameters'].values()):
            raise ValueError('Matrix parameters must be unsigned 32-bit integers')
        case_plusargs(row)
    a.kernel = kernel
    return selected


def case_plusargs(row, vcd=False):
    """Paths are relative to the copied export; subprocess never uses a shell."""
    name = row['case_name']
    result = ['+CASE_NAME=' + name, '+KERNEL=' + row['kernel'],
              '+RESULTS_FILE=results.jsonl', '+AXI_FILE=' + name + '-axi.jsonl']
    mapping = dict(mode='MODE', words='WORDS', operations='OPS', stride='STRIDE', seed='SEED', n='N')
    for key, value in row['parameters'].items():
        if key not in mapping:
            raise ValueError('Unsupported matrix parameter: ' + key)
        result.append('+%s=%d' % (mapping[key], value))
    if vcd:
        result.append('+VCD_FILE=' + name + '.vcd')
    return result


def execute(command, cwd, log, env, timeout):
    """Terminate the entire vendor process group on timeout."""
    with log.open('wb') as handle:
        proc = subprocess.Popen(command, cwd=str(cwd), env=env, stdout=handle,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            return 124


def identity(command, env):
    result = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=30, universal_newlines=True)
    if result.returncode:
        raise ValueError('Tool identity command failed: ' + command[0])
    return result.stdout.strip()


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        stamp, ident, scratch, entry, source, commands = resolve(a)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 2
    plan = dict(mode=a.mode, vivado=a.vivado, vcs_bin=a.vcs_bin, simlib=str(a.simlib),
                scratch=str(scratch), entry=str(entry), commands=commands,
                cases=a.selected_cases,
                profile_path=str(a.profile_path), profile_id=a.target_profile['profile_id'],
                limitation=None if source or a.prepared else 'Legacy HBM reference exporter unavailable')
    if a.dry_run:
        print(json.dumps(plan, indent=2))
        return 0
    if a.detach:
        session = a.session or ident
        if subprocess.run(['tmux', 'has-session', '-t', session], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            print('ERROR: tmux session already exists', file=sys.stderr)
            return 2
        dest = a.work_root / 'vcs' / 'tmux'
        dest.mkdir(parents=True, exist_ok=True)
        args = list(sys.argv[1:] if argv is None else argv)
        args.remove('--detach')
        from detached import command as detached_command
        command = detached_command(ROOT, '05_run_vcs.sh', args)
        command += ' > ' + shlex.quote(str(dest / (session + '.log'))) + ' 2>&1'
        return subprocess.call(['tmux', 'new-session', '-d', '-s', session, command])
    if entry.exists() or scratch.exists():
        print('ERROR: Run ID collision', file=sys.stderr)
        return 2
    entry.mkdir(parents=True)
    scratch.mkdir(parents=True)
    env = os.environ.copy()
    env['PATH'] = str(a.vcs_bin) + os.pathsep + env.get('PATH', '')
    env['J'] = str(a.jobs)
    env['VCS_VCD'] = '1' if a.vcd else '0'
    env['VCS_SIMLIB_DIR'] = str(a.simlib)
    env['VCS_TARGET_ARCH'] = 'amd64'
    env.setdefault('VCS_HOME', str(Path(a.vcs_bin).expanduser().resolve().parent))
    timing = dict(total_time_s=None, export_time_s=None, compile_time_s=None, elab_time_s=None, sim_time_s=None,
                  jobs=a.jobs, phases_s={})
    manifest = dict(vendor_sim_id=ident, date_utc=stamp.isoformat(), simulator='vcs',
                    simulator_ver=None, vivado_ver=None, board=a.board, memory=a.memory,
                    case_name=a.case, mode=a.mode, code_commit=None, hw_ref_id=a.hw_ref,
                    has_vcd=False, simlib_setup_sha256=None, core_cycles=None, drain_cycles=None,
                    status='failed', exit_code=1, local_state='full_local', timing=timing,
                    notes=a.notes or '', simlib=str(a.simlib), pin_check_skipped=a.skip_pin_check,
                    license_env_set=any(env.get(k) for k in ('LM_LICENSE_FILE', 'SNPSLMD_LICENSE_FILE', 'XILINXD_LICENSE_FILE')))
    started = time.monotonic()
    rows = []
    code = 1
    error = None
    try:
        manifest['code_commit'] = identity(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], env)
        manifest['simulator_ver'] = identity([str(Path(a.vcs_bin) / 'vcs'), '-full64', '-ID'], env)
        manifest['vivado_ver'] = identity([a.vivado, '-version'], env)
        if a.mode == 'kernel-export' and not re.search(r'Vivado\s+v?2022\.2\b', manifest['vivado_ver']):
            raise ValueError('Vivado 2022.2 required for kernel-export')
        if a.mode == 'hbm-reference' and source is None:
            raise ValueError('Reviewed config/export_example_vcs.tcl and integration exporter are absent; supply --mode export-dir --export-dir')
        if a.mode == 'hbm-reference' and not a.skip_pin_check:
            pins = json.loads((ROOT / 'fpga/hbm_reference/config/software-versions.json').read_text())
            if (pins['vivado']['version'] not in manifest['vivado_ver']
                    or pins['vcs']['version'] not in manifest['simulator_ver']):
                raise ValueError('Historical reference tool versions do not match reviewed pins')
        if not a.skip_pin_check and not a.compile_simlib:
            receipt = a.simlib / 'vivado-release.txt'
            if not receipt.is_file() or receipt.read_text().strip() not in manifest['vivado_ver']:
                raise ValueError('Simlib Vivado release receipt missing or mismatched; use --skip-pin-check only after review')
        if a.compile_simlib:
            a.simlib.mkdir(parents=True, exist_ok=True)
            tcl = scratch / 'compile_simlib.tcl'
            tcl.write_text('lassign $argv bin output\ncompile_simlib -simulator vcs -simulator_exec_path $bin -directory $output -family virtexuplus -no_systemc_compile -language all -library all -force\n')
            code = execute([a.vivado, '-mode', 'batch', '-source', str(tcl), '-tclargs', a.vcs_bin, str(a.simlib)], scratch, entry / 'simlib.log', env, a.timeout)
            if code:
                raise ValueError('Simlib compilation failed')
            release = re.search(r'20\d\d\.\d+', manifest['vivado_ver'])
            if release:
                (a.simlib / 'vivado-release.txt').write_text(release.group(0) + '\n')
        setup = a.simlib / 'synopsys_sim.setup'
        manifest['simlib_setup_sha256'] = hashlib.sha256(setup.read_bytes()).hexdigest()
        cwd = scratch / 'export'
        if a.mode == 'kernel-export':
            command = [sys.executable, str(ROOT / 'scripts/export_vcs_kernel.py'),
                       '--board', a.board, '--memory', a.memory, '--prepared', a.prepared,
                       '--simlib', str(a.simlib), '--vivado', a.vivado, '--vcs-bin', a.vcs_bin,
                       '--profile', str(a.profile_path), '--out', str(cwd)]
            if a.ddr_xci:
                command += ['--ddr-xci', a.ddr_xci]
            begin = time.monotonic()
            code = execute(command, scratch, entry / 'export.log', env, a.timeout)
            timing['export_time_s'] = time.monotonic() - begin
            timing['phases_s']['export'] = timing['export_time_s']
            if code:
                raise ValueError('Vendor kernel export failed; see export.log')
            exported = json.loads((cwd / 'export_manifest.json').read_text())
            if exported['profile_sha256'] != exporter.digest(a.profile_path) or exported['kernel'] != a.kernel:
                raise ValueError('Export provenance differs from selected profile/kernel')
            for key in ('profile_path', 'profile_sha256', 'profile_id', 'part', 'memory_ip'):
                manifest[key] = exported[key]
            shutil.copyfile(str(cwd / 'export_manifest.json'), str(entry / 'export_manifest.json'))
        else:
            shutil.copytree(str(source), str(cwd), symlinks=False)
            with (cwd / 'synopsys_sim.setup').open('a') as handle:
                handle.write('\nOTHERS=' + str(setup) + '\n')
        code = 0
        for phase, command in commands:
            if phase == 'simulate' and a.selected_cases:
                # Reject stale results from the source export before any case runs.
                for stale in cwd.rglob('*'):
                    if stale.is_file() and stale.name in ('results.jsonl', 'vcs-results.jsonl'):
                        stale.unlink()
                timing['sim_time_s'] = 0.0
                for row in a.selected_cases:
                    name = row['case_name']
                    result_path = cwd / 'results.jsonl'
                    if result_path.exists():
                        result_path.unlink()
                    begin = time.monotonic()
                    case_code = execute(command + case_plusargs(row, a.vcd), cwd,
                                        entry / ('simulate-' + name + '.log'), env, a.timeout)
                    elapsed = time.monotonic() - begin
                    timing['sim_time_s'] += elapsed
                    timing['phases_s']['simulate:' + name] = elapsed
                    if result_path.is_file():
                        case_rows = [json.loads(line) for line in result_path.read_text().splitlines() if line.strip()]
                    else:
                        case_rows = []
                    if len(case_rows) != 1 or case_rows[0].get('case') != name:
                        raise ValueError('Expected exactly one fresh result for ' + name)
                    result = case_rows[0]
                    result['exec_time_s'] = elapsed
                    result['sim_time_s'] = elapsed
                    result['exit_code'] = case_code
                    rows.append(result)
                    (entry / 'results.jsonl').write_text(''.join(json.dumps(item) + '\n' for item in rows))
                    if case_code or result.get('functional_status') not in ('pass', 'passed'):
                        code = code or case_code or 1
                for trace in cwd.glob('*-axi.jsonl'):
                    shutil.copyfile(str(trace), str(entry / trace.name))
                break
            begin = time.monotonic()
            code = execute(command, cwd, entry / (phase + '.log'), env, a.timeout)
            elapsed = time.monotonic() - begin
            timing['phases_s'][phase] = elapsed
            key = dict(compile='compile_time_s', elaborate='elab_time_s', simulate='sim_time_s').get(phase)
            if key:
                timing[key] = elapsed
            if code:
                break
        for names, output in ([] if a.selected_cases else [(['vcs-results.jsonl', 'results.jsonl'], 'results.jsonl'), (['vcs-axi.jsonl', 'axi_trace.jsonl'], 'axi_trace.jsonl')]):
            matches = [p for p in cwd.rglob('*') if p.name in names and p.is_file()]
            if len(matches) > 1:
                raise ValueError('Ambiguous simulation output: ' + output)
            if matches:
                shutil.copyfile(str(matches[0]), str(entry / output))
        if (entry / 'results.jsonl').exists():
            rows = [json.loads(line) for line in (entry / 'results.jsonl').read_text().splitlines() if line.strip()]
        if not rows or any(r.get('functional_status', r.get('status')) not in ('pass', 'passed') for r in rows):
            code = code or 1
        if a.vcd:
            for i, wave in enumerate(cwd.rglob('*.vcd')):
                target = entry / 'waveforms' / ('%d-' % i + wave.name)
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(str(wave), str(target))
                manifest['has_vcd'] = True
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        code = code or 1
        error = str(exc)
    timing['total_time_s'] = time.monotonic() - started
    timing['build_time_s'] = (timing['compile_time_s'] + timing['elab_time_s']
                              if timing['compile_time_s'] is not None and timing['elab_time_s'] is not None else None)
    timing['exec_time_s'] = timing['sim_time_s']
    manifest.update(status='passed' if code == 0 else 'failed', exit_code=code, error=error,
                    cases_total=len(rows), cases_passed=sum(
                        r.get('functional_status', r.get('status')) in ('pass', 'passed')
                        and r.get('exit_code', 0) == 0 for r in rows))
    if len(rows) == 1:
        for key in ('core_cycles', 'drain_cycles'):
            manifest[key] = rows[0].get(key)
    columns = 'case_name status core_cycles drain_cycles axi_reads axi_writes total_time_s export_time_s compile_time_s elab_time_s build_time_s sim_time_s exec_time_s extra_json'.split()
    with (entry / 'case_metrics.tsv').open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, delimiter='\t')
        writer.writeheader()
        for row in rows or [{}]:
            metric = {k: row.get(k) for k in columns}
            metric.update(case_name=row.get('case', a.case), status=manifest['status'], extra_json=json.dumps(row))
            metric.update({k: timing[k] for k in columns if k in timing})
            if a.selected_cases and row:
                passed = row.get('functional_status') in ('pass', 'passed') and row.get('exit_code') == 0
                metric.update(status='passed' if passed else 'failed',
                              sim_time_s=row.get('sim_time_s'), exec_time_s=row.get('exec_time_s'))
            writer.writerow(metric)
    (entry / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (entry / 'env_check.json').write_text(json.dumps({k: manifest[k] for k in ('simulator_ver', 'vivado_ver', 'license_env_set', 'error')}, indent=2))
    logs = sorted(entry.glob('*.log'))
    (entry / 'vcs.log').write_bytes(b'\n'.join(p.read_bytes() for p in logs) + (error or '').encode())
    register = [sys.executable, str(ROOT / 'scripts/catalog.py'), 'register', str(entry), '--kind', 'vendor_sims', '--store', str(a.store)]
    if not a.update_ledger:
        register.append('--no-ledger')
    registered = subprocess.call(register)
    print(entry)
    return code or registered


if __name__ == '__main__':
    sys.exit(main())
