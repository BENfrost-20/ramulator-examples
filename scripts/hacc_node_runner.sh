#!/usr/bin/env bash
set -euo pipefail
export XILINX_XRT="${HACC_XRT_ROOT:-/opt/xilinx/xrt}"
export PATH="$XILINX_XRT/bin:$PATH"
export LD_LIBRARY_PATH="$XILINX_XRT/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
if [[ ${1:-} == exec ]]; then
    exec 9>"/tmp/hacc-runner-${USER:-user}-$(hostname -s).lock"
    flock -n 9 || { echo 'Another execution owns this node.' >&2; exit 1; }
fi
python3 - "$@" <<'PY'
import argparse
import csv
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tarfile
import time


def call(args):
    return subprocess.check_output(args, stderr=subprocess.STDOUT, universal_newlines=True)


def norm(value):
    return str(value).replace('-', '').lower()


def build(path):
    path = Path(path)
    data = json.loads((path / 'manifest.json').read_text())
    result = {k: data.get(k) for k in ('board', 'memory')}
    if isinstance(result['memory'], dict):
        resources = list(result['memory'].values())
        kinds = {'hbm' if str(v).startswith('HBM[') else 'ddr' if str(v).startswith('DDR[') else '' for v in resources}
        if len(kinds) != 1 or '' in kinds:
            raise ValueError('Ambiguous bundle memory mapping')
        result['memory'] = kinds.pop()
    if (result['board'], result['memory']) in (('xcu55c', 'ddr'), ('xcu250', 'hbm')):
        raise ValueError('Unsupported board/memory combination')
    result['platform_shell'] = data.get('platform_shell') or data.get('platform_receipt_shell')
    result['interface_uuid'] = norm(data.get('interface_uuid') or data.get('xclbin', {}).get('interface_uuid', ''))
    if not result['platform_shell'] or not result['interface_uuid']:
        report = next((p for p in (path / 'timing/xclbin-info.txt', path / 'xclbin-info.txt') if p.is_file()), None)
        info = report.read_text() if report else None
        bundle = path / 'hacc-bundle.tar.gz'
        if info is None and bundle.is_file():
            # Inspect metadata only; never extract an archive during build inspection.
            with tarfile.open(str(bundle), 'r:gz') as archive:
                files = {}
                for member in archive.getmembers():
                    name = member.name
                    while name.startswith('./'):
                        name = name[2:]
                    if name in ('manifest.json', 'timing/xclbin-info.txt', 'xclbin-info.txt'):
                        if not member.isfile() or name in files:
                            raise ValueError('Invalid or duplicate bundle metadata: ' + name)
                        files[name] = member
                if 'manifest.json' in files:
                    with archive.extractfile(files['manifest.json']) as stream:
                        bundled = json.load(stream)
                    result['platform_shell'] = result['platform_shell'] or bundled.get('platform_shell') or bundled.get('platform_receipt_shell')
                    result['interface_uuid'] = result['interface_uuid'] or norm(bundled.get('interface_uuid') or bundled.get('xclbin', {}).get('interface_uuid', ''))
                for name in ('timing/xclbin-info.txt', 'xclbin-info.txt'):
                    if name in files:
                        with archive.extractfile(files[name]) as stream:
                            info = stream.read().decode('utf-8')
                        break
        if info is None and (not result['platform_shell'] or not result['interface_uuid']):
            executable = shutil.which('xclbinutil')
            if not executable:
                raise ValueError('Missing build platform/interface metadata: provide timing/xclbin-info.txt, bundle metadata, or xclbinutil')
            info = call([executable, '--info', '--input', str(path / 'fpga_kernel.xclbin')])
        for key, label in [('platform_shell', 'Platform VBNV'), ('interface_uuid', 'UUID (IINTF)')]:
            match = re.search(re.escape(label) + r':\s*(\S+)', info or '')
            if match and not result[key]:
                result[key] = norm(match[1]) if key == 'interface_uuid' else match[1]
    if not all(result.values()):
        raise ValueError('Build requires board, memory, platform_shell and interface_uuid')
    kernel = data.get('kernel') or data.get('case_name') or data.get('case') or data.get('generation', {}).get('case')
    if kernel:
        result['kernel'] = kernel
    if data.get('tool_release'):
        result['tool_release'] = data['tool_release']
    for key in ('ila_variant', 'capture_protocol'):
        if key in data:
            result[key] = data[key]
    return result


def matrix_plan(text, metadata):
    plan = json.loads(text)
    targets = {('xcu55c', 'hbm'), ('xcu280', 'hbm'), ('xcu280', 'ddr'), ('xcu250', 'ddr')}
    if ((plan['board'], plan['memory']) not in targets or
            any(plan[k] != metadata.get(k) for k in ('board', 'memory', 'kernel')) or
            metadata.get('tool_release') != '2022.2'):
        raise ValueError('Matrix target/kernel or Vivado/Vitis 2022.2 bundle mismatch')
    if not isinstance(plan['matrix_id'], str) or not plan['matrix_id'] or not plan['cases']:
        raise ValueError('Missing matrix identity or cases')
    names = set()
    for case in plan['cases']:
        name, params = case['case_name'], case['parameters']
        if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*', name) or name in names:
            raise ValueError('Invalid or duplicate matrix case_name')
        names.add(name)
        keys = {'n'} if plan['kernel'] == 'memory_probe_single' else {'mode', 'words', 'operations', 'stride', 'seed'}
        if set(params) != keys or any(type(v) is not int or not 0 <= v <= 0xffffffff for v in params.values()):
            raise ValueError('Invalid matrix parameters')
        if plan['kernel'] == 'memory_probe_single':
            valid = params['n'] == 513 and case['buffer_init'] == dict(kind='linear_u32', multiplier=7, offset=3)
        elif plan['kernel'] == 'memory_benchmark':
            w, op, stride, mode = (params[k] for k in ('words', 'operations', 'stride', 'mode'))
            valid = (4 <= w <= 262144 and not w & (w-1) and 1 <= op <= 16384 and mode < 7 and
                     stride < (w//2 if mode == 5 else w) and case['buffer_init'] == dict(
                         kind='hacc_xorshift32_v1', discard_prefix_words=16, guard_words=64,
                         guard_value=0xa5a5a5a5, byte_order='little'))
        else:
            valid = False
        if not valid:
            raise ValueError('Invalid matrix kernel or initializer contract')
    return plan


def run_matrix(plan, host, out, receipt):
    """Use existing host CLIs; never substitute logical traffic for DRAM counters."""
    columns = 'case_name status core_cycles drain_cycles dram_reads dram_writes wall_time_s build_time_s exec_time_s extra_json'.split()
    rows = []
    modes = ('repeat', 'chase', 'stride', 'word-write', 'byte-write', 'mixed', 'read4')
    receipt['exec_s'] = 0
    for case in plan['cases']:
        params, name = case['parameters'], case['case_name']
        row = dict.fromkeys(columns, '')
        row.update(case_name=name, status='FAIL', build_time_s=None)
        dest = out / (name + ('.csv' if plan['kernel'] == 'memory_benchmark' else '.jsonl'))
        if plan['kernel'] == 'memory_benchmark':
            command = host + ['trace', modes[params['mode']]] + [str(params[k]) for k in ('words', 'operations', 'stride', 'seed')] + [str(dest)]
        else:
            command = host + [str(params['n']), '1', '60', str(dest)]
        details = dict(parameters=params, buffer_init=case['buffer_init'], command=command,
                       measurement='Xclbin is pre-programmed before the case loop; see manifest timing.program_time_s and timing.host_build_time_s for shared programming and host build. Per-case wall time includes host process, DMA, kernel execution and oracle checks; DRAM counters unmeasured.')
        before = time.monotonic()
        elapsed = None
        try:
            with (out / (name + '.log')).open('w') as log:
                # The trace CLI is also the existing single-case runtime interface.
                # No ILA acquisition is requested here; release its stdin gate directly.
                result = subprocess.run(command, input='go\n' if plan['kernel'] == 'memory_benchmark' else '',
                                        universal_newlines=True, stdout=log, stderr=subprocess.STDOUT)
            elapsed = time.monotonic() - before
            row.update(wall_time_s=elapsed, exec_time_s=elapsed)
            receipt['exec_s'] += elapsed
            if result.returncode:
                raise ValueError('Matrix host failed: ' + name)
            if plan['kernel'] == 'memory_benchmark':
                with dest.open() as stream:
                    observed = list(csv.DictReader(stream))
                if len(observed) != 1:
                    raise ValueError('Expected exactly one host row')
                measured = observed[0]
                expected = dict(mode=modes[params['mode']], words=str(params['words']),
                    operations=str(params['operations']), stride_words=str(params['stride']), seed=str(params['seed']), repetition='0', status='pass')
                if any(measured.get(k) != v for k, v in expected.items()):
                    raise ValueError('Host case/parameters/status mismatch')
                details.update(logical_reads=measured.get('logical_reads'), logical_writes=measured.get('logical_writes'), checksum=measured.get('checksum'))
            else:
                observed = [json.loads(line) for line in dest.read_text().splitlines() if line.strip()]
                if len(observed) != 1:
                    raise ValueError('Expected exactly one probe row')
                measured = observed[0]
                if (measured.get('case') != 'memory_probe_single' or measured.get('n') != params['n'] or
                        measured.get('repetition') != 0 or measured.get('functional_status') != 'pass' or
                        measured.get('mode') != 'physical_board'):
                    raise ValueError('Probe case/parameters/status mismatch')
            core, drain = int(measured['core_cycles']), int(measured['drain_cycles'])
            if core <= 0 or drain < core:
                raise ValueError('Invalid host counters')
            row.update(core_cycles=core, drain_cycles=drain, status='PASS')
        except Exception as exc:
            details['error'] = str(exc)
            raise
        finally:
            if elapsed is None:
                elapsed = time.monotonic() - before
                row.update(wall_time_s=elapsed, exec_time_s=elapsed)
                receipt['exec_s'] += elapsed
            row['extra_json'] = json.dumps(details)
            rows.append(row)
            with (out / 'case_metrics.tsv').open('w', newline='') as stream:
                writer = csv.DictWriter(stream, columns, delimiter='\t', lineterminator='\n')
                writer.writeheader()
                writer.writerows(rows)


def cards(tool, device=None):
    # Both XRT CLI generations support a JSON output file.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / 'inventory.json'
        command = [tool, 'examine', '--format', 'JSON', '--output', str(output)]
        if device:
            command += ['-d', device, '-r', 'platform']
        text = call(command)
        data = json.loads(output.read_text() if output.exists() else text)
    found = []
    def walk(obj):
        if isinstance(obj, list):
            for item in obj:
                walk(item)
        if not isinstance(obj, dict):
            return
        bdf = obj.get('bdf') or obj.get('device_id')
        if device and not bdf and 'platforms' in obj:
            bdf = device
        if bdf and re.fullmatch(r'[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.1', bdf):
            flat = {}
            def flatten(value):
                if isinstance(value, dict):
                    for k, v in value.items():
                        if k.lower() == 'interface_uuids' and isinstance(v, list):
                            flat[k.lower()] = next((item for item in v if isinstance(item, str) and item), '')
                        if not isinstance(v, (dict, list)):
                            flat[k.lower()] = v
                        flatten(v)
                elif isinstance(value, list):
                    for v in value:
                        flatten(v)
            flatten(obj)
            found.append(dict(bdf=bdf.lower(), platform_shell=flat.get('platform_shell') or flat.get('vbnv') or flat.get('shell') or flat.get('name') or flat.get('platform'), interface_uuid=norm(flat.get('interface_uuid') or flat.get('interface_uuids') or flat.get('interface') or ''), status=str(flat.get('status') or flat.get('device_status') or ('ready' if flat.get('is_ready') is True else 'unknown')).lower()))
        else:
            for value in obj.values():
                walk(value)
    walk(data)
    if not device:
        for index, card in enumerate(found):
            if not card['platform_shell'] or not card['interface_uuid']:
                detail = cards(tool, card['bdf'])
                if detail:
                    found[index] = dict(card, **{k: v for k, v in detail[0].items() if v and v != 'unknown'})
    return found


def select(tool, metadata, explicit=None):
    available = cards(tool)
    # XRT 2.16 user-PF reports may omit the interface UUID on 2RP base shells.
    matches = [c for c in available if c['platform_shell'] == metadata['platform_shell']
               and (not c['interface_uuid'] or c['interface_uuid'] == metadata['interface_uuid'])
               and (not explicit or c['bdf'] == explicit.lower())]
    if len(matches) != 1:
        raise ValueError('Expected unique matching card; available cards: ' + json.dumps(available))
    return matches[0]


def reset(tool, bdf):
    start = time.monotonic()
    help_text = call([tool, 'reset', '--help'])
    force = '--force' if '--force' in help_text else '-f'
    call([tool, 'reset', '-d', bdf, force])
    for attempt in range(30):
        try:
            if any(c['bdf'] == bdf and c['status'] in ('ready', 'online', 'normal', 'healthy') for c in cards(tool)):
                return time.monotonic() - start
        except (ValueError, subprocess.CalledProcessError):
            pass
        time.sleep(1)
    raise ValueError('Card did not return online and ready after reset: ' + bdf)


p = argparse.ArgumentParser()
p.add_argument('command', choices=['inventory', 'inspect-build', 'select-bdf', 'reset', 'exec'])
p.add_argument('staged_dir', nargs='?')
p.add_argument('--staged')
p.add_argument('--bdf')
p.add_argument('--out')
p.add_argument('--action', choices=['run', 'trace', 'ila'])
p.add_argument('--no-reset', action='store_true')
p.add_argument('--extra-args', default='')
p.add_argument('--cases', default='repeat,chase,stride,word-write,byte-write,mixed,read4')
p.add_argument('--vivado-bin')
p.add_argument('--hw-server')
p.add_argument('--hw-device')
p.add_argument('--xvc-device')
p.add_argument('--matrix-json', help='Validated, kernel-selected matrix plan from the local runner')
a = p.parse_args()
try:
    if a.command == 'inspect-build':
        print(json.dumps(build(a.staged_dir)))
        sys.exit(0)
    tool = shutil.which('xrt-smi') or shutil.which('xbutil')
    if not tool:
        raise ValueError('XRT CLI not found')
    version = call([tool, '--version']).strip()
    if a.command == 'inventory':
        print(json.dumps(dict(hostname=socket.gethostname(), xrt_tool=tool, xrt_version=version, cards=cards(tool))))
    elif a.command == 'select-bdf':
        print(select(tool, build(a.staged_dir), a.bdf)['bdf'])
    elif a.command == 'reset':
        if not a.bdf:
            raise ValueError('--bdf is required')
        print(json.dumps(dict(reset_s=reset(tool, a.bdf))))
    else:
        if not a.staged or not a.out or not a.action:
            raise ValueError('exec requires --staged, --out and --action')
        start = time.monotonic()
        out = Path(a.out).resolve()
        out.mkdir(parents=True, exist_ok=False)
        receipt = dict(hostname=socket.gethostname(), xrt_tool=tool, xrt_version=version, action=a.action, reset_performed=False, reset_s=0, exec_s=0, exit_code=1)
        exec_start = None
        try:
            if a.action == 'ila':
                modes = a.cases.split(',')
                if (len(set(modes)) != len(modes) or any(m not in
                        ('repeat', 'chase', 'stride', 'word-write', 'byte-write', 'mixed', 'read4') for m in modes)):
                    raise ValueError('Invalid or duplicate single-ILA cases')
            metadata = build(a.staged)
            if a.action == 'ila':
                info = json.loads((Path(a.staged) / 'manifest.json').read_text())
                expected_variant = metadata['board'][2:] + '-' + metadata['memory'] + '-single-suite'
                if (info.get('ila_variant') != expected_variant or
                        metadata.get('tool_release') != '2022.2'):
                    raise ValueError('ILA capture requires a single-ILA suite bundle')
            plan = matrix_plan(a.matrix_json, metadata) if a.matrix_json else None
            if plan and (a.action != 'run' or a.extra_args):
                raise ValueError('Matrix execution requires run without --extra-args')
            if plan:
                receipt['matrix_id'] = plan['matrix_id']
                (out / 'matrix_plan.json').write_text(json.dumps(plan, indent=2) + '\n')
            receipt.update(select(tool, metadata, a.bdf))
            if not a.no_reset:
                receipt['reset_s'] = reset(tool, receipt['bdf'])
                receipt['reset_performed'] = True
            exec_start = time.monotonic()
            shutil.copytree(a.staged, str(out / 'payload'))
            work = out / 'payload'
            os.chdir(str(work))
            os.environ.pop('XCL_EMULATION_MODE', None)
            def logged(command, name):
                with (out / name).open('w') as log:
                    subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
            if not (work / 'host').is_file():
                before_build = time.monotonic()
                try:
                    logged(['python3', 'build.py'], 'host-build.log')
                finally:
                    receipt['host_build_s'] = time.monotonic() - before_build
            else:
                receipt['host_build_s'] = 0
            host = ['./host', 'fpga_kernel.xclbin', receipt['bdf']]
            extra = shlex.split(a.extra_args)
            if plan:
                before_program = time.monotonic()
                try:
                    logged([tool, 'program', '--device', receipt['bdf'], '--user', host[1]], 'program.log')
                finally:
                    receipt['program_s'] = time.monotonic() - before_program
                run_matrix(plan, host, out, receipt)
            elif a.action == 'run':
                for mode, repeat, count in [('smoke', '1', 7), ('sweep', '3', 219)]:
                    dest = out / (mode + '.csv')
                    logged(host + [mode, repeat, str(dest)] + extra, mode + '.log')
                    with dest.open() as stream:
                        rows = list(csv.DictReader(stream))
                    if len(rows) != count or any(r.get('status') != 'pass' for r in rows):
                        raise ValueError('Incorrect passing row count: ' + mode)
            else:
                if a.action == 'trace':
                    command = host + ['trace', 'read4', '65536', '1', '0', '12345', str(out / 'host.csv')]
                    logged(command + extra, 'host.log')
                else:
                    if extra:
                        raise ValueError('Use --vivado-bin, --hw-device and --xvc-device for ILA configuration')
                    for key, value in [('HACC_VIVADO_BIN', a.vivado_bin),
                                       ('HACC_HW_DEVICE', a.hw_device),
                                       ('HACC_XVC_DEVICE', a.xvc_device),
                                       ('HACC_HW_SERVER', a.hw_server)]:
                        if value:
                            os.environ[key] = value
                    logged(['bash', 'ila-single/run-suite-hacc.sh', str(out),
                            receipt['bdf'], a.cases], 'capture.log')
            receipt['exit_code'] = 0
        except Exception as exc:
            (out / 'error.log').write_text(str(exc) + '\n')
            print(str(exc), file=sys.stderr)
        finally:
            if not a.matrix_json:
                receipt['exec_s'] = time.monotonic() - exec_start if exec_start else 0
            receipt['total_node_s'] = time.monotonic() - start
            (out / 'node_receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
        sys.exit(receipt['exit_code'])
except (ValueError, OSError, tarfile.TarError, subprocess.CalledProcessError) as exc:
    print('ERROR: ' + str(exc), file=sys.stderr)
    sys.exit(1)
PY
