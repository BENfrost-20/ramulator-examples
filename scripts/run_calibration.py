#!/usr/bin/env python3
"""Calibrate full prepared accelerator RTL using Verilator and Ramulator2."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def arguments(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--board', required=True, choices=['xcu55c', 'xcu280', 'xcu250'])
    p.add_argument('--memory', required=True, choices=['hbm', 'ddr'])
    p.add_argument('--prepared', required=True, type=Path)
    p.add_argument('--config', type=Path)
    p.add_argument('--calibration', type=Path)
    p.add_argument('--matrix', type=Path, default=ROOT / 'scripts/matrices/calibration_matrix.json')
    p.add_argument('--cases')
    p.add_argument('--period-ns', type=float)
    p.add_argument('--jobs', type=int, default=int(os.environ.get('J') or '8'))
    for key in ('hw-ref', 'session'):
        p.add_argument('--' + key)
    for key in ('tag', 'notes'):
        p.add_argument('--' + key, default='')
    for flag in ('no-vcd', 'compress-vcd', 'dry-run', 'detach', 'update-ledger'):
        p.add_argument('--' + flag, action='store_true')
    p.add_argument('--store', type=Path, default=Path(os.environ.get('THESIS_STORE') or '~/thesis-store'))
    p.add_argument('--work-root', type=Path, default=Path(os.environ.get('WORK_ROOT') or os.environ.get('TMPDIR') or '/tmp'))
    a = p.parse_args(argv)
    if (a.board, a.memory) not in {('xcu55c','hbm'),('xcu280','hbm'),('xcu280','ddr'),('xcu250','ddr')}:
        p.error('Unsupported board/memory combination')
    if a.jobs < 1 or (a.period_ns is not None and (not math.isfinite(a.period_ns) or a.period_ns <= 0)):
        p.error('Jobs and period must be positive and finite')
    for key in ('tag', 'session'):
        value = getattr(a, key)
        if value and not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', value):
            p.error('Invalid ' + key)
    if a.compress_vcd and a.no_vcd:
        p.error('--compress-vcd requires VCD output')
    for key in ('prepared','matrix','store','work_root'):
        setattr(a, key, getattr(a, key).expanduser().resolve())
    for key in ('store','work_root'):
        path = getattr(a,key)
        if path == ROOT or ROOT in path.parents:
            p.error('Store and scratch must be outside repository')
    if any(ch.isspace() for ch in str(a.work_root)):
        p.error('Build scratch path cannot contain whitespace')
    a.profile_memory = a.memory
    directory = ROOT / 'scripts/profiles' / a.memory
    a.config = (a.config or directory / 'ramulator.yaml').expanduser().resolve()
    a.calibration = (a.calibration or directory / 'calibration.xml').expanduser().resolve()
    try:
        from scripts.export_vcs_kernel import inspect_prepared
        from scripts.kernel_verilator import period
        from scripts.calibration_profile import parse_calibration
        info = inspect_prepared(a.prepared)
        cases = select_matrix_cases(load_matrix(a.matrix, a.board, a.memory), info['kernel'], a.cases)
        if not a.config.is_file() or b'!include' in a.config.read_bytes():
            raise ValueError('Select a readable self-contained YAML')
        ns, _ = period(a, cases)
        a.resolved_calibration = parse_calibration(a.calibration, ns)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.error(str(exc))
    return a, cases, {}


def load_matrix(path, board, memory):
    """Validate the host contract before creating any run artifacts."""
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
    result = []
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
        result.append(dict(name=name, kernel=kernel, parameters=params,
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


def main(argv=None):
    try:
        a, cases, profile = arguments(argv)
        if a.detach and not a.dry_run:
            from scripts.detached import launch
            return launch(ROOT, '03_run_calibration.sh', argv, a.work_root,
                          a.session or 'calibration-' + str(os.getpid()))
        from scripts.kernel_verilator import execute
        return execute(a, cases, profile)
    except (OSError, ValueError, KeyError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
