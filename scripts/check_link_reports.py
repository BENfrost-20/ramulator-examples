#!/usr/bin/env python3
"""Audit an existing routed link and register report hashes before bundling."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ('route-status.rpt', 'implementation-timing.rpt', 'implementation-drc.rpt',
           'xclbin-info.txt')


def check(linked, vivado, xclbinutil, period):
    linked = linked.resolve()
    receipt = linked / 'build.json'
    build = json.loads(receipt.read_text())
    if build['target'] != 'hw' or build['platform']['tool_release'] != '2022.2':
        raise ValueError('Report audit requires a completed Vivado 2022.2 hardware link')
    binary = linked / 'fpga_kernel.xclbin'
    if hashlib.sha256(binary.read_bytes()).hexdigest() != build['xclbin_sha256']:
        raise ValueError('Linked xclbin differs from build receipt')
    checkpoint = linked / 'temp/link/vivado/vpl/prj/prj.runs/impl_1/level0_wrapper_routed.dcp'
    if not checkpoint.is_file() or not checkpoint.stat().st_size:
        raise ValueError('Missing routed checkpoint: ' + str(checkpoint))
    timing = linked / 'timing'
    timing.mkdir(exist_ok=True)
    # Never leave a previously accepted receipt valid after a failed re-audit.
    build.pop('implementation_reports_sha256', None)
    build['implementation_timing'] = 'Routed implementation audit pending.'
    receipt.write_text(json.dumps(build, indent=2) + '\n')
    for name in REPORTS:
        path = timing / name
        if path.exists():
            path.unlink()
    with (timing / 'xclbin-info.txt').open('w') as stream:
        subprocess.run([xclbinutil, '--info', '--input', str(binary)], stdout=stream, check=True)
    with (timing / 'check.log').open('w') as stream:
        subprocess.run([vivado, '-mode', 'batch', '-nojournal', '-nolog', '-source',
                        str(ROOT / 'fpga/tcl/check_implementation.tcl'), '-tclargs',
                        str(checkpoint), str(timing), str(period)], cwd=str(timing),
                       stdout=stream, stderr=subprocess.STDOUT, check=True)
    reports = {name: (timing / name).read_bytes() for name in REPORTS}
    if any(not data for data in reports.values()):
        raise ValueError('Missing routed implementation report contents')
    build['implementation_reports_sha256'] = {
        name: hashlib.sha256(data).hexdigest() for name, data in reports.items()}
    build['implementation_timing'] = 'Routed Vivado 2022.2 setup, hold and route checks passed.'
    temporary = receipt.with_suffix('.tmp')
    temporary.write_text(json.dumps(build, indent=2) + '\n')
    temporary.replace(receipt)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--link-dir', type=Path, required=True)
    p.add_argument('--period-ns', type=float, required=True)
    p.add_argument('--vivado', default=os.environ.get('FPGA_VIVADO') or 'vivado')
    p.add_argument('--xclbinutil', default=os.environ.get('FPGA_XCLBINUTIL') or 'xclbinutil')
    a = p.parse_args()
    if not 0 < a.period_ns < float('inf'):
        p.error('--period-ns must be positive and finite')
    check(a.link_dir, a.vivado, a.xclbinutil, a.period_ns)


if __name__ == '__main__':
    main()
