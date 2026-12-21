#!/usr/bin/env python3
"""Stage portable HACC bundles and collect cataloged hardware runs."""
import argparse
import atexit
import csv
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['inventory', 'stage', 'run', 'trace', 'ila'])
    for key in ('node', 'booking', 'build', 'stage-node', 'bdf', 'tag', 'notes', 'extra-args', 'remotes-env'):
        p.add_argument('--' + key)
    for key in ('no-reset', 'skip-stage', 'dry-run', 'no-ledger'):
        p.add_argument('--' + key, action='store_true')
    p.add_argument('--store', default=os.environ.get('THESIS_STORE', '~/thesis-store'))
    p.add_argument('--ledger-dir', default=str(ROOT / 'ledger'))
    p.add_argument('--matrix', type=Path, help='Run matrix cases compatible with the single --build bundle')
    p.add_argument('--cases', help='Comma-separated canonical matrix case names')
    for key in ('vivado-bin', 'hw-device', 'xvc-device', 'hw-server'):
        p.add_argument('--' + key, default=os.environ.get('HACC_' + key.upper().replace('-', '_')))
    a = p.parse_args()
    if a.action == 'ila' and a.matrix:
        p.error('ILA uses suite mode names through --cases, not a simulation matrix')
    if a.action == 'ila' and a.cases:
        from fpga.calibration.benchmark.ila_single.suite_trace import MODES
        names = a.cases.split(',')
        if len(set(names)) != len(names) or any(n not in MODES for n in names):
            p.error('Invalid or duplicate single-ILA cases')
    if a.cases is not None and not a.matrix and a.action != 'ila':
        p.error('--cases requires --matrix')
    if a.matrix and (a.action != 'run' or a.extra_args):
        p.error('--matrix requires run and cannot be combined with --extra-args')
    user = os.environ.get('HACC_USER', '')
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_-]*', user) or user.lower() in ('user', 'username', 'eth_username', 'your_username'):
        p.error('Set a non-placeholder HACC_USER in scripts/remotes.env')
    node = (a.stage_node or a.node or os.environ.get('HACC_BUILD_NODE')) if a.action == 'stage' else a.node
    if not node or not re.fullmatch(r'[A-Za-z0-9_.-]+', node):
        p.error('--node is required (stage may use HACC_BUILD_NODE)')
    if '.' not in node:
        domain = os.environ.get('HACC_DOMAIN', '')
        if not re.fullmatch(r'[A-Za-z0-9.-]+', domain):
            p.error('Set HACC_DOMAIN')
        node += '.' + domain
    workspace = os.environ.get('HACC_REMOTE_WORK', 'hacc-workspace')
    if not re.fullmatch(r'[A-Za-z0-9_/-]+', workspace) or workspace.startswith('/') or '..' in workspace.split('/'):
        p.error('HACC_REMOTE_WORK must be a safe HOME-relative path')
    execution = a.action in ('run', 'trace', 'ila')
    if execution and not a.booking:
        p.error('--booking is required')
    for label, value in [('booking', a.booking), ('tag', a.tag)]:
        if value and not re.fullmatch(r'[A-Za-z0-9_-]+', value):
            p.error('Invalid ' + label)
    store = Path(a.store).expanduser().resolve()
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='hacc-local-') as tmp:
        tmp = Path(tmp)
        payload = None
        metadata = {}
        matrix_plan = None
        matrix_bytes = None
        if a.action != 'inventory':
            if not a.build:
                p.error('--build is required')
            source = Path(a.build).expanduser()
            if not source.exists():
                source = store / 'builds' / a.build
            source_id = source.name.replace('.tar.gz', '')
            if source.is_dir() and (source / 'hacc-bundle.tar.gz').is_file():
                # Stage the same portable payload for a store directory and its bundle.
                source = source / 'hacc-bundle.tar.gz'
            if source.is_dir():
                payload = source.resolve()
            else:
                payload = tmp / 'payload'
                payload.mkdir()
                with tarfile.open(str(source), 'r:gz') as archive:
                    for member in archive.getmembers():
                        if member.issym() or member.islnk() or not (member.isfile() or member.isdir()) or Path(member.name).is_absolute() or '..' in Path(member.name).parts:
                            raise ValueError('Unsafe bundle member: ' + member.name)
                    archive.extractall(str(payload))
            metadata = json.loads(subprocess.check_output(['bash', str(ROOT / 'scripts/hacc_node_runner.sh'), 'inspect-build', str(payload)], universal_newlines=True))
            build_id = json.loads((payload / 'manifest.json').read_text()).get('build_id') or source_id
            if not re.fullmatch(r'[A-Za-z0-9_.-]+', build_id) or build_id in ('.', '..'):
                raise ValueError('Unsafe build ID')
            staged = workspace + '/staged/' + build_id
            if a.matrix:
                from scripts.run_calibration import load_matrix, select_matrix_cases
                if metadata.get('tool_release') != '2022.2':
                    raise ValueError('Matrix execution requires a Vivado/Vitis 2022.2 bundle')
                matrix_bytes = a.matrix.read_bytes()
                matrix_snapshot = tmp / 'matrix.json'
                matrix_snapshot.write_bytes(matrix_bytes)
                cases = load_matrix(matrix_snapshot, metadata['board'], metadata['memory'])
                selected = select_matrix_cases(cases, metadata.get('kernel', ''), a.cases)
                matrix_plan = dict(matrix_id=selected[0]['matrix_id'], board=metadata['board'],
                    memory=metadata['memory'], kernel=metadata['kernel'],
                    cases=[dict(case_name=c['name'], parameters=c['parameters'],
                                buffer_init=c['buffer_init']) for c in selected])
                print(json.dumps(matrix_plan, indent=2))
        now = datetime.datetime.now(datetime.timezone.utc)
        run_id = now.strftime('%Y%m%d_%H%M%S') + '_{board}_{memory}_hw-'.format(**metadata) + a.action if execution else None
        if matrix_plan:
            run_id += '-' + now.strftime('%f')
        if a.tag and execution:
            run_id += '-' + a.tag
        if execution:
            if not re.fullmatch(r'[A-Za-z0-9_.-]+', run_id):
                raise ValueError('Unsafe board or memory metadata')
            remote_out = workspace + '/runs/booking-' + a.booking + '/' + run_id
            entry = store / 'hw_runs' / run_id
        # A short /tmp path stays well below Darwin's UNIX socket limit.
        socket = '/tmp/hacc-cm-{}-{}.sock'.format(os.getpid(), tmp.name[-6:])
        options = ['-o', 'ControlMaster=auto', '-o', 'ControlPath=' + socket, '-o', 'ControlPersist=10m', '-o', 'ConnectTimeout=12']
        target = user + '@' + node
        def ssh(command, **kw):
            cmd = ['ssh'] + options + [target, command]
            if a.dry_run:
                print(shlex.join(cmd))
                return 0
            return subprocess.run(cmd, **kw).returncode
        def rsync(src, dest):
            cmd = ['rsync', '-rltvz', '--partial', '--progress', '-e', shlex.join(['ssh'] + options), str(src), str(dest)]
            if a.dry_run:
                print(shlex.join(cmd))
            else:
                subprocess.run(cmd, check=True)
        def checked(command):
            if ssh(command):
                raise ValueError('Remote command failed: ' + command)
        if not a.dry_run:
            checked('true')
            atexit.register(subprocess.run, ['ssh', '-S', socket, '-O', 'exit', target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        runner = workspace + '/bin/hacc_node_runner.sh'
        stage_start = time.monotonic()
        checked('mkdir -p ' + shlex.quote(workspace + '/bin'))
        rsync(ROOT / 'scripts/hacc_node_runner.sh', target + ':' + runner)
        if payload is not None and not a.skip_stage:
            sums = []
            for file in sorted(payload.rglob('*')):
                if file.is_symlink():
                    raise ValueError('Symlink in local bundle')
                if file.is_file() and file.name != 'HACC_STAGE_SHA256SUMS':
                    relative = file.relative_to(payload).as_posix()
                    if '\n' in relative or '\\' in relative:
                        raise ValueError('Unsafe bundle filename')
                    sums.append(hashlib.sha256(file.read_bytes()).hexdigest() + '  ' + relative + '\n')
            checksum = ''.join(sums)
            digest = hashlib.sha256(checksum.encode()).hexdigest()
            marker = staged + '/.hacc-sha256'
            if a.dry_run or ssh('test "$(cat ' + shlex.quote(marker) + ' 2>/dev/null)" = ' + shlex.quote(digest)):
                # Never overwrite a different staged build: it may be in use.
                checked('test ! -e ' + shlex.quote(staged) + ' && mkdir -p ' + shlex.quote(staged))
                rsync(str(payload) + '/', target + ':' + staged + '/')
                sums_name = 'HACC_STAGE_SHA256SUMS' if (payload / 'HACC_SHA256SUMS').exists() else 'HACC_SHA256SUMS'
                sums_path = tmp / sums_name
                sums_path.write_text(checksum)
                rsync(sums_path, target + ':' + staged + '/' + sums_name)
                checked('cd ' + shlex.quote(staged) + ' && sha256sum -c ' + sums_name + ' && printf %s ' + shlex.quote(digest) + ' > .hacc-sha256')
        stage_s = time.monotonic() - stage_start
        if a.action == 'inventory':
            return ssh('bash ' + shlex.quote(runner) + ' inventory')
        if a.action == 'stage':
            return 0
        command = ['bash', runner, 'exec', '--action', a.action, '--staged', staged, '--out', remote_out]
        if a.bdf:
            command += ['--bdf', a.bdf]
        if a.no_reset:
            command += ['--no-reset']
        if a.action == 'ila':
            for key in ('cases', 'vivado_bin', 'hw_device', 'xvc_device', 'hw_server'):
                if getattr(a, key):
                    command += ['--' + key.replace('_', '-'), getattr(a, key)]
        if a.extra_args:
            command += ['--extra-args', a.extra_args]
        if matrix_plan:
            command += ['--matrix-json', json.dumps(matrix_plan, separators=(',', ':'))]
        code = ssh(shlex.join(command))
        if a.dry_run:
            rsync(target + ':' + remote_out + '/', entry)
            print('Store entry: ' + str(entry))
            return 0
        entry.mkdir(parents=True, exist_ok=False)
        collect_start = time.monotonic()
        rsync(target + ':' + remote_out + '/', str(entry) + '/')
        collect_s = time.monotonic() - collect_start
        receipt_path = entry / 'node_receipt.json'
        receipt = json.loads(receipt_path.read_text()) if receipt_path.exists() else {}
        manifest = dict(metadata, hw_run_id=run_id, date_utc=now.isoformat(), build_id=build_id, booking_id=a.booking, hacc_node=node, action=a.action, run_kind=a.action, local_state='full_local', notes=a.notes or '', exit_code=code or receipt.get('exit_code', 1))
        if a.action == 'ila':
            manifest['source_build_manifest_sha256'] = hashlib.sha256((payload / 'manifest.json').read_bytes()).hexdigest()
            manifest['capture_configuration'] = {key: getattr(a, key) for key in
                ('vivado_bin', 'hw_server', 'hw_device', 'xvc_device')}
        for key in ('bdf', 'reset_performed', 'platform_shell', 'interface_uuid'):
            manifest[key] = receipt.get(key, metadata.get(key))
        files = list(entry.rglob('*'))
        manifest.update(has_ila=a.action == 'ila' and any(f.name == 'single.csv' for f in files), has_xrt_trace=any('trace' in f.name and f.suffix in ('.csv', '.json') for f in files), has_vcd=any(f.suffix == '.vcd' for f in files))
        rows = []
        if a.action == 'ila':
            for host_csv in sorted(entry.glob('*/*.csv')):
                with host_csv.open() as stream:
                    rows.extend(csv.DictReader(stream))
            manifest['selected_cases'] = (a.cases or 'repeat,chase,stride,word-write,byte-write,mixed,read4').split(',')
        for name in (() if matrix_plan else ('smoke.csv', 'sweep.csv', 'host.csv')):
            if (entry / name).exists():
                with (entry / name).open() as stream:
                    rows.extend(csv.DictReader(stream))
        if matrix_plan:
            (entry / 'matrix.json').write_bytes(matrix_bytes)
            metrics = entry / 'case_metrics.tsv'
            if metrics.exists():
                with metrics.open() as stream:
                    rows = list(csv.DictReader(stream, delimiter='\t'))
            expected = [c['case_name'] for c in matrix_plan['cases']]
            if ([r.get('case_name') for r in rows] != expected or
                    any(r.get('status') != 'PASS' for r in rows)):
                manifest['exit_code'] = manifest['exit_code'] or 1
            # Retain exact canonical coverage even after reset/build/program failure. Missing
            # cases have no measurements; never synthesize counters or timings.
            from scripts.run_hls import METRICS, write_table
            observed = {r.get('case_name'): r for r in rows}
            rows = [observed.get(name) or dict(dict.fromkeys(METRICS, ''), case_name=name,
                        status='FAIL', extra_json=json.dumps({'error': 'No completed node measurement'}))
                    for name in expected]
            write_table(metrics, METRICS, rows, '\t')
            manifest.update(matrix_id=matrix_plan['matrix_id'], selected_cases=expected,
                            has_ila=False,
                            matrix_sha256=hashlib.sha256(matrix_bytes).hexdigest())
        manifest.update(cases_total=len(matrix_plan['cases']) if matrix_plan else len(rows),
                        cases_passed=sum(r.get('status', '').lower() == 'pass' for r in rows))
        missing_time = None if matrix_plan else 0
        phases = dict(stage_s=stage_s, collect_s=collect_s, reset_s=receipt.get('reset_s', missing_time), exec_s=receipt.get('exec_s', missing_time))
        manifest['timing'] = dict(total_time_s=time.monotonic() - start, exec_time_s=phases['exec_s'], phases_s=phases)
        if matrix_plan:
            manifest['timing']['host_build_time_s'] = receipt.get('host_build_s')
            manifest['timing']['phases_s']['host_build_s'] = receipt.get('host_build_s')
            manifest['timing']['program_time_s'] = receipt.get('program_s')
            manifest['timing']['phases_s']['program_s'] = receipt.get('program_s')
            manifest['timing_note'] = 'Xclbin is pre-programmed before the case loop; shared programming and host build are recorded in timing.program_time_s and timing.host_build_time_s. Execution is per-case host process wall time including DMA, kernel execution and oracle checks; FPGA build belongs to build_id.'
        (entry / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        command = [sys.executable, str(ROOT / 'scripts/catalog.py'), 'register', str(entry), '--kind', 'hw_runs', '--store', str(store), '--ledger-dir', a.ledger_dir]
        if a.no_ledger:
            command += ['--no-ledger']
        subprocess.run(command, check=True)
        if a.action == 'ila':
            subprocess.run([sys.executable, str(ROOT / 'scripts/catalog.py'), 'verify', str(entry)], check=True)
            print('Store entry: ' + str(entry))
        return manifest['exit_code']


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        sys.exit(1)
