#!/usr/bin/env python3
"""Build in external scratch, promote portable deliverables, and register provenance."""
import argparse
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fpga.catalog import select


def read(path):
    return json.loads(Path(path).read_text())


def external(path):
    path = Path(path).expanduser().resolve()
    if path == ROOT or ROOT in path.parents:
        raise ValueError('Scratch and store must be outside the repository: ' + str(path))
    return path


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--board', required=True, choices=[b['name'] for b in read(ROOT / 'boards.json')])
    p.add_argument('--memory', required=True, choices=['hbm', 'ddr'])
    p.add_argument('--case', required=True)
    p.add_argument('--promote-scratch', type=Path, help='Verify and promote completed external scratch without rebuilding')
    p.add_argument('--period-ns', type=float, default=10)
    p.add_argument('--jobs', type=int)
    p.add_argument('--fix-adapter-log2', action='store_true',
                   help='Opt in to the adapter log2 fix during generation/preparation/packaging')
    for key in ('memory-maps', 'platform', 'tag', 'notes', 'session'):
        p.add_argument('--' + key)
    for key in ('ila', 'detach', 'no-tmux', 'skip-pin-check', 'update-ledger', 'dry-run'):
        p.add_argument('--' + key, action='store_true')
    p.add_argument('--store', default=os.environ.get('THESIS_STORE', '~/thesis-store'))
    p.add_argument('--work-root', default=os.environ.get('WORK_ROOT') or os.environ.get('TMPDIR') or tempfile.gettempdir())
    p.add_argument('--extra-args', default='')
    return p


def configure(a):
    cases = select([a.case])
    if len(cases) != 1 or cases[0]['name'] != a.case:
        raise ValueError('Specify one exact supported case')
    if (a.board == 'xcu55c' and a.memory != 'hbm') or (a.board == 'xcu250' and a.memory != 'ddr'):
        raise ValueError('Impossible board/memory combination')
    if a.ila and (a.case != 'memory_benchmark' or a.period_ns != 10):
        raise ValueError('Single ILA requires the 10 ns memory_benchmark contract')
    if not math.isfinite(a.period_ns) or a.period_ns <= 0:
        raise ValueError('Period must be positive and finite')
    a.jobs = a.jobs if a.jobs is not None else int(os.environ.get('FPGA_JOBS') or os.environ.get('J') or '8')
    if a.jobs <= 0:
        raise ValueError('Jobs must be positive')
    if a.no_tmux and (a.detach or a.session):
        raise ValueError('--no-tmux conflicts with --detach/--session')
    for label, value in [('tag', a.tag), ('session', a.session)]:
        if value and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', value):
            raise ValueError('Invalid ' + label)
    if a.promote_scratch:
        if a.detach or a.session or a.extra_args or a.fix_adapter_log2:
            raise ValueError('--promote-scratch conflicts with detach/session and generation switches')
        a.promote_scratch = external(a.promote_scratch)
        for folder in ('out/prepared-1', 'linked'):
            if not (a.promote_scratch / folder).is_dir():
                raise ValueError('Missing scratch directory: ' + folder)
        a.no_tmux = True
    a.store = external(a.store)
    a.work_root = external(a.work_root)
    if a.promote_scratch:
        return dict(os.environ, FPGA_VIVADO=os.environ.get('FPGA_VIVADO', 'vivado')), [], []
    platform = a.platform or os.environ.get('FPGA_PLATFORM_' + a.board.upper())
    if not platform or not Path(platform).expanduser().is_file():
        raise ValueError('Set --platform or FPGA_PLATFORM_' + a.board.upper() + ' to a development .xpfm')
    env = dict(os.environ)
    platform_receipts = {
        ('xcu55c', 'hbm'): 'u55c-2022.2.json',
        ('xcu280', 'hbm'): 'u280-hbm-2022.2.json',
        ('xcu280', 'ddr'): 'u280-ddr-2022.2.json',
        ('xcu250', 'ddr'): 'u250-ddr-2022.2.json',
    }
    env.setdefault('FPGA_PLATFORM_RECEIPT', str(
        ROOT / 'fpga/profiles' / platform_receipts[(a.board, a.memory)]))
    default_receipt = ROOT / 'fpga/bambu-receipt.json'
    if ('FPGA_TOOLCHAIN_RECEIPT' not in env and not env.get('FPGA_BAMBU_SOURCE')
            and default_receipt.is_file()):
        env['FPGA_TOOLCHAIN_RECEIPT'] = str(default_receipt)
    env['FPGA_PLATFORM_' + a.board.upper()] = str(Path(platform).expanduser().resolve())
    profiles = read(os.environ.get('FPGA_PROFILE', ROOT / 'fpga/profiles/boards.json'))
    profile = profiles[a.board]
    maps = shlex.split(a.memory_maps.replace(',', ' ')) if a.memory_maps else []
    # An alternate memory profile must be explicitly verified by the site.
    if not any(r.startswith(a.memory.upper()) for r in profile['resources']):
        raise ValueError('Selected deployment profile has no ' + a.memory + ' resources; set FPGA_PROFILE to a verified profile')
    if not maps:
        maps = ['m_axi_{}={}'.format(i, r) for i, r in enumerate([r for r in profile['resources'] if r.startswith(a.memory.upper())][:cases[0]['banks']])]
    for item in maps:
        if '=' not in item or item.split('=', 1)[1] not in profile['resources'] or not item.split('=', 1)[1].startswith(a.memory.upper()):
            raise ValueError('Invalid memory mapping: ' + item)
    env['FPGA_MEMORY_MAPS'] = ','.join(maps)
    env['FPGA_BAMBU'] = env.get('FPGA_BAMBU') or str(Path(env['BAMBU_HLS']) / 'bin/bambu') if env.get('BAMBU_HLS') else env.get('FPGA_BAMBU', 'bambu')
    env['FPGA_VIVADO'] = env.get('FPGA_VIVADO') or env.get('VIVADO') or shutil.which('vivado') or 'vivado'
    env['FPGA_VPP'] = env.get('FPGA_VPP') or shutil.which('v++') or 'v++'
    env['PATH'] = os.pathsep.join(str(Path(env[k]).resolve().parent) for k in ('FPGA_BAMBU', 'FPGA_VIVADO', 'FPGA_VPP') if Path(env[k]).is_file()) + os.pathsep + env.get('PATH', '')
    extra = shlex.split(a.extra_args)
    # Only non-structural driver switches may be supplied: ownership of outputs,
    # target, reuse, environment and phase boundaries remains with this wrapper.
    if any(arg not in ('--fix-adapter-log2', '--no-fix-adapter-log2') for arg in extra):
        raise ValueError('--extra-args accepts only adapter-log2 switches')
    return env, maps, extra


def verify_bundle(archive, a):
    """Check safe paths, complete payload digests and requested identity."""
    with tarfile.open(str(archive), 'r:gz') as handle:
        members = {}
        for member in handle.getmembers():
            path = Path(member.name)
            if (path.is_absolute() or '..' in path.parts or
                    not (member.isfile() or member.isdir()) or
                    path.as_posix() in members):
                raise ValueError('Unsafe or duplicate bundle member: ' + member.name)
            members[path.as_posix()] = member
        def content(name):
            if name not in members or not members[name].isfile():
                raise ValueError('Missing bundle file: ' + name)
            return handle.extractfile(members[name]).read()
        checked = set()
        for line in content('SHA256SUMS').decode('utf-8').splitlines():
            match = re.fullmatch(r'([0-9a-fA-F]{64})  (.+)', line)
            if not match or match[2] in checked:
                raise ValueError('Invalid SHA256SUMS entry')
            digest, name = match.groups()
            if hashlib.sha256(content(name)).hexdigest() != digest.lower():
                raise ValueError('SHA256SUMS mismatch: ' + name)
            checked.add(name)
        expected = {name for name, member in members.items()
                    if member.isfile() and name != 'SHA256SUMS'}
        if checked != expected:
            raise ValueError('SHA256SUMS does not cover the complete payload')
        info = json.loads(content('manifest.json'))
        memory = info.get('memory')
        memory_ok = memory == a.memory
        if isinstance(memory, dict):
            memory_ok = bool(memory) and all(
                isinstance(value, str) and value.startswith(a.memory.upper() + '[')
                for value in memory.values())
        if info.get('board') != a.board or info.get('case') != a.case or not memory_ok:
            raise ValueError('Bundle board/memory/case mismatch')
        if bool(info.get('ila_files_sha256')) != a.ila:
            raise ValueError('Bundle ILA variant mismatch')
        if a.ila:
            from fpga.deploy import SINGLE_ILA_FILES
            expected_variant = a.board[2:] + '-' + a.memory + '-single-suite'
            debug = info['ila_files_sha256']
            if info.get('ila_variant') != expected_variant or set(debug) != set(SINGLE_ILA_FILES):
                raise ValueError('Expected a complete single-ILA suite bundle')
            for name, expected_digest in debug.items():
                if hashlib.sha256(content(name)).hexdigest() != expected_digest:
                    raise ValueError('Single-ILA artifact fingerprint mismatch: ' + name)


def extract_bundle(archive, entry):
    with tarfile.open(str(archive), 'r:gz') as handle:
        for member in handle.getmembers():
            path = Path(member.name)
            if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
                raise ValueError('Unsafe bundle member: ' + member.name)
        handle.extractall(str(entry))


def execute(a, env, maps, extra, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    build_id = now.strftime('%Y%m%d_%H%M%S_%f' if a.promote_scratch else '%Y%m%d_%H%M%S') + '_' + '_'.join([a.board, a.memory, a.case]) + ('-ila' if a.ila else '') + ('-' + a.tag if a.tag else '')
    scratch = a.promote_scratch or a.work_root / 'vivado' / build_id
    out = scratch / 'out'
    linked = scratch / 'linked'
    entry = a.store / 'builds' / build_id
    config = scratch / 'build.env.sh'
    env.update(FPGA_BUILD_ROOT=str(out), FPGA_IP_CACHE=str(a.work_root / 'vivado/ip-cache/2022.2' / (a.board + '-' + a.memory)), FPGA_TMUX_ROOT=str(a.work_root / 'vivado/tmux'), FPGA_JOBS=str(a.jobs), FPGA_SYNTH_JOBS=str(a.jobs), FPGA_IMPL_JOBS=str(a.jobs), FPGA_THREADS=str(min(a.jobs, 8)), FPGA_TMUX_MODE='off')
    base = ['bash', str(ROOT / 'fpga/build.sh'), '--no-tmux', '--env', str(config), '--board', a.board, '--case', a.case, '--period', str(a.period_ns), '--platform', env.get('FPGA_PLATFORM_' + a.board.upper(), ''), '--jobs', str(a.jobs), '--synth-jobs', str(a.jobs), '--impl-jobs', str(a.jobs), '--threads', str(min(a.jobs, 8)), '--target', 'hw', '--output', str(out)] + extra
    if a.fix_adapter_log2:
        base.append('--fix-adapter-log2')
    for mapping in maps:
        base += ['--memory', mapping]
    prepared = out / 'prepared-1'
    run = [sys.executable, str(ROOT / 'fpga/run.py')]
    link = run + ['link', '--board', a.board, '--tests', a.case, '--prepared', str(prepared), '--target', 'hw', '--link-dir', str(linked), '--synth-jobs', str(a.jobs)]
    for mapping in maps:
        link += ['--memory', mapping]
    link += ['--ila-single'] if a.ila else ['--ip-cache', env['FPGA_IP_CACHE']]
    bundle = scratch / 'hacc-bundle.tar.gz'
    report_check = [sys.executable, str(ROOT / 'scripts/check_link_reports.py'),
                    '--link-dir', str(linked), '--period-ns', str(a.period_ns),
                    '--vivado', env['FPGA_VIVADO'], '--xclbinutil',
                    env.get('FPGA_XCLBINUTIL') or shutil.which('xclbinutil') or 'xclbinutil']
    commands = [
        ('hls_s', base + ['--stop-after', 'generate']),
        ('prepare_s', base + ['--resume', '--stop-after', 'prepare']),
        ('package_s', base + ['--resume', '--stop-after', 'package']),
        ('link_s', link),
        ('report_check_s', report_check),
        ('export_s', run + ['bundle', '--prepared', str(prepared),
                            '--link-dir', str(linked), '--output', str(bundle)]),
    ]
    if a.promote_scratch:
        commands = [('report_check_s', report_check)] + ([] if bundle.exists() else [commands[-1]])
        if bundle.exists():
            verify_bundle(bundle, a)
    if a.dry_run:
        print('Scratch: ' + str(scratch) + '\nStore entry: ' + str(entry))
        print('Build environment: ' + json.dumps({k: v for k, v in env.items() if k.startswith('FPGA_')}, sort_keys=True))
        if not a.skip_pin_check:
            print(shlex.join(['bash', str(ROOT / 'scripts/00_check_env.sh'), '--require-sim', '--strict-pin', '--out', str(scratch / 'env_check.json')]))
        for _, cmd in commands:
            print(shlex.join(cmd))
        return 0
    if a.detach or a.session or (not a.no_tmux and not os.environ.get('TMUX')):
        session = a.session or 'fpga-' + now.strftime('%Y%m%d-%H%M%S')
        tmux = os.environ.get('FPGA_TMUX_BIN', 'tmux')
        if subprocess.run([tmux, 'has-session', '-t', '=' + session], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            raise ValueError('tmux session already exists: ' + session)
        logs = a.work_root / 'vivado/tmux'
        logs.mkdir(parents=True, exist_ok=True)
        launcher = logs / (session + '-launch.sh')
        with launcher.open('w') as handle:
            handle.write('#!/usr/bin/env bash\nset -o pipefail\n')
            for key, value in env.items():
                if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key):
                    handle.write('export {}={}\n'.format(key, shlex.quote(value)))
            args = [arg for arg in sys.argv[1:] if arg not in ('--detach', '--no-tmux')]
            if '--session' in args:
                index = args.index('--session')
                del args[index:index + 2]
            args = [arg for arg in args if not arg.startswith('--session=')]
            sys.path.insert(0, str(ROOT / 'scripts'))
            from detached import command as detached_command
            handle.write(detached_command(ROOT, '04_build_fpga.sh', args + ['--no-tmux'], env) + ' 2>&1 | tee ' + shlex.quote(str(logs / (session + '.log'))) + '\n')
        launcher.chmod(0o700)
        subprocess.run([tmux, 'new-session', '-d', '-s', session, 'bash ' + shlex.quote(str(launcher))], check=True)
        print('Started tmux session: ' + session)
        return 0
    if not a.promote_scratch:
        scratch.mkdir(parents=True, exist_ok=False)
    entry.mkdir(parents=True, exist_ok=False)
    if not a.promote_scratch:
        real_vpp = env['FPGA_VPP']
        vpp_launcher = scratch / 'vpp.sh'
        vpp_launcher.write_text('#!/usr/bin/env bash\nset -e\nfor arg in "$@"; do\n  if [[ $arg == --link ]]; then\n    exec ' + shlex.quote(real_vpp) + ' "$@" --vivado.impl.jobs ' + str(a.jobs) + ' --vivado.param general.maxThreads=' + str(min(a.jobs, 8)) + '\n  fi\ndone\nexec ' + shlex.quote(real_vpp) + ' "$@"\n')
        vpp_launcher.chmod(0o700)
        env['FPGA_VPP'] = str(vpp_launcher)
        config.write_text(''.join('export {}={}\n'.format(k, shlex.quote(v)) for k, v in sorted(env.items()) if k.startswith('FPGA_') or k in ('BAMBU_HLS', 'VIVADO', 'VITIS')))
    start = time.monotonic()
    phases = dict.fromkeys(('hls_s', 'prepare_s', 'package_s', 'link_s'))
    code = 0
    error = None
    def invoke(command, phase, log):
        began = time.monotonic()
        try:
            log.write('$ ' + shlex.join(command) + '\n')
            log.flush()
            result = subprocess.run(command, env=env, cwd=str(scratch), stdout=log, stderr=subprocess.STDOUT)
            if result.returncode:
                raise subprocess.CalledProcessError(result.returncode, command)
        finally:
            phases[phase] = time.monotonic() - began
    with (entry / 'build.log').open('w') as log:
        try:
            if not a.skip_pin_check:
                invoke(['bash', str(ROOT / 'scripts/00_check_env.sh'), '--require-sim', '--strict-pin', '--out', str(entry / 'env_check.json')], 'pin_check_s', log)
            else:
                (entry / 'env_check.json').write_text(json.dumps({'skipped': True}))
            for phase, command in commands:
                invoke(command, phase, log)
                if phase == 'package_s':
                    receipt = {'manifest_sha256': hashlib.sha256((prepared / 'manifest.json').read_bytes()).hexdigest(), 'xo_sha256': hashlib.sha256((prepared / 'fpga_kernel.xo').read_bytes()).hexdigest(), 'wall_seconds': phases[phase]}
                    (prepared / 'package.json').write_text(json.dumps(receipt))
            if a.promote_scratch:
                verify_bundle(bundle, a)
            shutil.copy2(str(bundle), str(entry / bundle.name))
            extract_bundle(bundle, entry)
        except (OSError, ValueError, tarfile.TarError, subprocess.CalledProcessError) as exc:
            code = getattr(exc, 'returncode', 1) or 1
            error = str(exc)
            log.write('ERROR: ' + error + '\n')
    # Keep selected reports, never entire vendor implementation directories.
    for folder in (out, linked):
        if folder.exists():
            for file in folder.rglob('*'):
                relative = file.relative_to(folder)
                if file.is_symlink() or not file.is_file() or any(part in ('_x', 'temp', 'ip-cache') for part in relative.parts):
                    continue
                if file.suffix in ('.rpt', '.txt', '.json', '.log', '.xo', '.ltx'):
                    dest = entry / 'reports' / folder.name / relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(str(file), str(dest))
    info = read(entry / 'manifest.json') if (entry / 'manifest.json').exists() else {}
    origin_keys = ('code_commit', 'bambu_rev', 'rtl_git_revision', 'host_git_revision',
                   'fix_adapter_log2', 'prepared_rtl_sha256', 'rtl_source_sha256')
    origin = info.get('origin_provenance') or {key: info[key] for key in origin_keys if key in info}
    if not (entry / 'env_check.json').exists():
        (entry / 'env_check.json').write_text(json.dumps({'error': 'Environment check did not produce a receipt', 'exit_code': code}))
    check = read(entry / 'env_check.json')
    metadata = info.get('xclbin', {})
    info.update(build_id=build_id, date_utc=now.isoformat(), board=a.board, memory=a.memory, case_name=a.case, kernel=a.case, has_ila=a.ila, ila_enabled=a.ila, tool_release='2022.2', clock_ns=a.period_ns, variant='ila' if a.ila else 'base', local_state='full_local', notes=a.notes or '', exit_code=code, status='failed' if code else 'complete', error=error, platform_shell=info.get('platform_receipt_shell'), interface_uuid=str(metadata.get('interface_uuid', '')).replace('-', '').lower(), code_commit=check.get('repo', {}).get('commit'), bambu_rev=check.get('tools', {}).get('bambu', {}).get('revision'))
    if (prepared / 'host').is_file():
        shutil.copy2(str(prepared / 'host'), str(entry / 'host'))
    if (prepared / 'fpga_kernel.xo').is_file():
        shutil.copy2(str(prepared / 'fpga_kernel.xo'), str(entry / 'fpga_kernel.xo'))
    if a.promote_scratch:
        info['promoted_from_scratch'] = str(scratch)
        info['origin_provenance'] = origin
        info['promotion_provenance'] = dict(code_commit=check.get('repo', {}).get('commit'),
                                            command=sys.argv, date_utc=now.isoformat())
        # A promotion describes a new operation, not a new RTL generation.
        for key in ('code_commit', 'bambu_rev', 'fix_adapter_log2'):
            if key in origin:
                info[key] = origin[key]
            else:
                info.pop(key, None)
        info.setdefault('code_commit', origin.get('rtl_git_revision'))
    else:
        info['fix_adapter_log2'] = bool(a.fix_adapter_log2)
    for key in ('wns_ns', 'fmax_mhz', 'lut_used', 'ff_used', 'bram_used', 'uram_used', 'dsp_used'):
        info.setdefault(key, None)
    # Only extract explicitly labeled report values; absent evidence stays null.
    for report in (entry / 'reports').rglob('*.rpt'):
        text = report.read_text(errors='replace')
        if 'timing' in report.name.lower():
            match = re.search(r'WNS\(ns\).*?\n\s*[- \t]+\n\s*(-?\d+(?:\.\d+)?)', text, re.S)
            if match:
                info['wns_ns'] = float(match[1])
        for key, label in [('lut_used', 'CLB LUTs'), ('ff_used', 'CLB Registers'), ('bram_used', 'Block RAM Tile'), ('uram_used', 'URAM'), ('dsp_used', 'DSPs')]:
            match = re.search(r'\|\s*' + re.escape(label) + r'\s*\|\s*([\d,.]+)\s*\|', text)
            if match:
                info[key] = float(match[1].replace(',', ''))
    hls = [phases[key] for key in ('hls_s', 'prepare_s', 'package_s')]
    measured = dict(total_time_s=time.monotonic() - start,
                    hls_time_s=sum(hls) if all(value is not None for value in hls) else None,
                    impl_time_s=phases['link_s'], jobs=a.jobs, phases_s=phases)
    if a.promote_scratch:
        info['promotion_timing'] = measured
        info.setdefault('timing', dict.fromkeys(('total_time_s', 'hls_time_s', 'impl_time_s', 'jobs')))
    else:
        info['timing'] = measured
    # Bundle checksum lists describe the original bundle manifest, retained here.
    if (entry / 'manifest.json').exists():
        shutil.copy2(str(entry / 'manifest.json'), str(entry / 'bundle-manifest.json'))
    (entry / 'manifest.json').write_text(json.dumps(info, indent=2) + '\n')
    registration = [sys.executable, str(ROOT / 'scripts/catalog.py'), 'register', str(entry), '--kind', 'builds', '--store', str(a.store)]
    if not a.update_ledger:
        registration.append('--no-ledger')
    subprocess.run(registration, check=True)
    print('Build entry: ' + str(entry))
    return code


def main(argv=None):
    a = parser().parse_args(argv)
    env, maps, extra = configure(a)
    return execute(a, env, maps, extra)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        sys.exit(1)
