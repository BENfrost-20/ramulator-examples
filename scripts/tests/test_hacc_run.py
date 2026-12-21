"""Offline HACC CLI tests: all vendor and transport commands are doubles."""
import json
import ast
import csv
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / 'scripts/hacc_node_runner.sh'


class HaccTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.build = self.root / 'bundle'
        self.build.mkdir()
        (self.build / 'manifest.json').write_text(json.dumps(dict(board='testboard', memory='hbm', platform_receipt_shell='test_shell', xclbin=dict(interface_uuid='abcd-1234'))))
        (self.build / 'fpga_kernel.xclbin').touch()
        self.env = dict(os.environ, PATH=str(self.bin) + ':' + os.environ['PATH'], HACC_XRT_ROOT=str(self.root), HACC_USER='testaccount', HACC_DOMAIN='example.invalid', HACC_BUILD_NODE='build', HACC_REMOTE_WORK='hacc-workspace', CARDS='[]', CALL_LOG=str(self.root / 'calls'))
        self.mock('xrt-smi', '''import os,sys
with open(os.environ['CALL_LOG'],'a') as f: f.write(' '.join(sys.argv)+'\\n')
if '--version' in sys.argv: print('test XRT')
elif '--help' in sys.argv: print('--force')
elif 'examine' in sys.argv: print(os.environ['CARDS'])
elif 'program' in sys.argv:
    import time
    time.sleep(float(os.environ.get('PROGRAM_DELAY', '0')))
    raise SystemExit(int(os.environ.get('PROGRAM_EXIT', '0')))
''')

    def mock(self, name, code):
        import sys
        path = self.bin / name
        path.write_text('#!' + sys.executable + '\n' + code)
        path.chmod(0o755)

    def node(self, *args):
        return subprocess.run(['bash', str(RUNNER)] + list(args), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def cards(self, count=1, uuid='abcd1234'):
        self.env['CARDS'] = json.dumps([dict(bdf='0000:01:0{}.1'.format(i), platform_shell='test_shell', interface_uuid=uuid, status='ready') for i in range(count)])

    def test_unique_and_explicit(self):
        self.cards()
        result = self.node('select-bdf', str(self.build))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '0000:01:00.1')
        self.assertEqual(self.node('select-bdf', str(self.build), '--bdf', '0000:01:00.1').returncode, 0)
        self.cards(uuid='ffff')
        self.assertNotEqual(self.node('select-bdf', str(self.build), '--bdf', '0000:01:00.1').returncode, 0)

    def test_zero_and_multiple(self):
        for count in (0, 2):
            self.cards(count)
            result = self.node('select-bdf', str(self.build))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('available cards', result.stderr)

    def test_xbutil_fallback(self):
        (self.bin / 'xrt-smi').rename(self.bin / 'xbutil')
        self.cards()
        self.assertEqual(self.node('select-bdf', str(self.build)).returncode, 0)

    def test_reset_and_no_reset_receipts(self):
        manifest = self.build / 'manifest.json'
        info = json.loads(manifest.read_text())
        info['ila_variant'] = info['board'][2:] + '-hbm-single-suite'
        info['tool_release'] = '2022.2'
        manifest.write_text(json.dumps(info))
        self.mock('flock', 'pass\n')
        self.cards()
        self.mock('host', 'pass\n')
        import shutil
        shutil.copy2(str(self.bin / 'host'), str(self.build / 'host'))
        for action in ('run', 'trace', 'ila'):
            for skip in (False, True):
                out = self.root / (action + str(skip))
                args = ['exec', '--action', action, '--staged', str(self.build), '--out', str(out)]
                if skip:
                    args.append('--no-reset')
                self.node(*args)
                receipt = json.loads((out / 'node_receipt.json').read_text())
                self.assertEqual(receipt['reset_performed'], not skip)
                self.assertIn('total_node_s', receipt)
                self.assertNotIn('program_s', receipt)
        self.assertNotIn(' program ', (self.root / 'calls').read_text())

    def test_dry_run_no_transport_or_store(self):
        for name in ('ssh', 'rsync'):
            self.mock(name, 'raise RuntimeError("Network must not be used")\n')
        store = self.root / 'store'
        result = subprocess.run(['bash', str(ROOT / 'scripts/hacc_run.sh'), 'run', '--remotes-env', str(self.root / 'absent'), '--node', 'fpga', '--booking', 'test-booking', '--build', str(self.build), '--store', str(store), '--dry-run'], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('ControlMaster=auto', result.stdout)
        self.assertIn('/tmp/hacc-cm-', result.stdout)
        self.assertFalse(store.exists())

    def test_placeholder_user(self):
        self.env['HACC_USER'] = 'eth_username'
        result = subprocess.run(['bash', str(ROOT / 'scripts/hacc_run.sh'), 'inventory', '--node', 'fpga', '--remotes-env', str(self.root / 'absent')], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('HACC_USER', result.stderr)


if __name__ == '__main__':
    unittest.main()

class TransportTests(HaccTests):
    def transport(self):
        remote = self.root / 'remote'
        remote.mkdir()
        self.env['MOCK_REMOTE'] = str(remote)
        self.mock('ssh', '''import os,subprocess,sys
with open(os.environ['CALL_LOG'],'a') as f: f.write(repr(sys.argv)+'\\n')
if '-O' in sys.argv: sys.exit(0)
command=sys.argv[-1]
if ' exec ' in command:
    import shlex,json
    args=shlex.split(command)
    if '--matrix-json' in args:
        sys.exit(subprocess.call(command,shell=True,cwd=os.environ['MOCK_REMOTE']))
    out=args[args.index('--out')+1]
    from pathlib import Path
    dest=Path(os.environ['MOCK_REMOTE'])/out
    dest.mkdir(parents=True)
    (dest/'node_receipt.json').write_text(json.dumps(dict(bdf='0000:01:00.1',platform_shell='test_shell',interface_uuid='abcd1234',reset_performed=True,reset_s=0.1,exec_s=0.2,exit_code=0)))
    sys.exit(0)
sys.exit(subprocess.call(command,shell=True,cwd=os.environ['MOCK_REMOTE']))
''')
        self.mock('rsync', '''import os,sys,shutil
from pathlib import Path
with open(os.environ['CALL_LOG'],'a') as f: f.write(repr(sys.argv)+'\\n')
def path(value):
    return Path(os.environ['MOCK_REMOTE'])/value.split(':',1)[1] if ':' in value else Path(value)
src,dst=map(path,sys.argv[-2:])
if src.is_dir():
    dst.mkdir(parents=True,exist_ok=True)
    shutil.copytree(str(src),str(dst),dirs_exist_ok=True)
else:
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(str(src),str(dst))
''')
        # The transport double runs on the test interpreter, not the node runtime.
        return remote

    def local(self, action, *extra):
        return subprocess.run(['bash', str(ROOT / 'scripts/hacc_run.sh'), action, '--remotes-env', str(self.root / 'absent'), '--build', str(self.build), '--store', str(self.root / 'store'), '--ledger-dir', str(self.root / 'ledger')] + list(extra), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def test_mock_execution_registers_and_closes_master(self):
        import sqlite3
        self.transport()
        result = self.local('run', '--node', 'fpga', '--booking', 'test-booking')
        self.assertEqual(result.returncode, 0, result.stderr)
        manifests = list((self.root / 'store/hw_runs').glob('*/manifest.json'))
        self.assertEqual(len(manifests), 1)
        data = json.loads(manifests[0].read_text())
        self.assertEqual(data['booking_id'], 'test-booking')
        self.assertEqual(data['hacc_node'], 'fpga.example.invalid')
        self.assertEqual(data['bdf'], '0000:01:00.1')
        self.assertEqual(data['interface_uuid'], 'abcd1234')
        self.assertTrue(data['reset_performed'])
        self.assertEqual(set(data['timing']['phases_s']), {'stage_s', 'reset_s', 'exec_s', 'collect_s'})
        with sqlite3.connect(str(self.root / 'store/catalog.sqlite')) as db:
            self.assertEqual(db.execute('select count(*) from hw_runs').fetchone()[0], 1)
        self.assertTrue((self.root / 'ledger/hw_runs.tsv').exists())
        calls = (self.root / 'calls').read_text()
        self.assertIn('ControlMaster=auto', calls)
        self.assertIn('ControlPersist=10m', calls)
        self.assertIn('ConnectTimeout=12', calls)
        self.assertIn("'-O', 'exit'", calls)

    def test_stage_build_node_and_marker(self):
        remote = self.transport()
        result = self.local('stage')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((remote / 'hacc-workspace/staged/bundle/.hacc-sha256').exists())
        self.assertIn('testaccount@build.example.invalid', (self.root / 'calls').read_text())

class InventoryShapeTests(HaccTests):
    def test_nested_xrt_inventory(self):
        self.env['CARDS'] = json.dumps({'system': {'devices': [{'bdf': '0000:01:00.1', 'platform': {'static_region': {'vbnv': 'test_shell', 'interface_uuid': 'ABCD-1234'}}, 'status': 'ready'}]}})
        result = self.node('select-bdf', str(self.build))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_reset_command_failure_aborts_before_host(self):
        self.mock('flock', 'pass\n')
        self.mock('xrt-smi', '''import os,sys
if '--version' in sys.argv: print('test')
elif '--help' in sys.argv: print('--force')
elif 'reset' in sys.argv: sys.exit(1)
else: print(os.environ['CARDS'])
''')
        self.cards()
        out = self.root / 'failed'
        result = self.node('exec', '--action', 'run', '--staged', str(self.build), '--out', str(out))
        self.assertNotEqual(result.returncode, 0)
        receipt = json.loads((out / 'node_receipt.json').read_text())
        self.assertFalse(receipt['reset_performed'])
        self.assertEqual(receipt['exec_s'], 0)
        self.assertFalse((out / 'payload').exists())


class MatrixTests(TransportTests):
    targets = (('xcu55c', 'hbm'), ('xcu280', 'hbm'), ('xcu280', 'ddr'), ('xcu250', 'ddr'))

    def setUp(self):
        super().setUp()
        self.matrix = ROOT / 'scripts/matrices/calibration_matrix.json'

    def bundle(self, board, memory, kernel, mapped=False):
        data = dict(board=board, memory={'m_axi_0': 'HBM[0]' if memory == 'hbm' else 'DDR[0]'} if mapped else memory,
                    kernel=kernel, build_id='matrix-build', tool_release='2022.2',
                    platform_receipt_shell='test_shell', xclbin=dict(interface_uuid='abcd-1234'))
        (self.build / 'manifest.json').write_text(json.dumps(data))

    def install_host(self, fail=False):
        import shutil
        self.mock('flock', 'pass\n')
        self.mock('host', '''import csv,json,os,sys
from pathlib import Path
with open(os.environ['CALL_LOG'], 'a') as log: log.write('host-case\\n')
if sys.argv[3]=='trace':
    assert sys.stdin.read()=='go\\n'
    mode,words,operations,stride,seed=sys.argv[4:9]
    with open(sys.argv[9],'w',newline='') as stream:
        columns='mode words operations stride_words seed repetition logical_reads logical_writes core_cycles drain_cycles checksum status'.split()
        writer=csv.DictWriter(stream,columns)
        writer.writeheader()
        writer.writerow(dict(mode=mode,words=words,operations=operations,stride_words=stride,seed=seed,repetition=0,
                             logical_reads=128,logical_writes=0,core_cycles=10,drain_cycles=12,checksum=1,status='pass'))
else:
    assert sys.argv[3:6]==['513','1','60']
    Path(sys.argv[6]).write_text(json.dumps(dict(case='memory_probe_single',mode='physical_board',n=513,
        repetition=0,functional_status='pass',core_cycles=10,drain_cycles=12))+'\\n')
'''
            if not fail else 'raise SystemExit(1)\n')
        shutil.copy2(str(self.bin / 'host'), str(self.build / 'host'))
        self.cards()

    def plan(self, board, memory, kernel):
        from scripts.run_calibration import load_matrix, select_matrix_cases
        selected = select_matrix_cases(load_matrix(self.matrix, board, memory), kernel)
        return dict(matrix_id=selected[0]['matrix_id'], board=board, memory=memory, kernel=kernel,
                    cases=[dict(case_name=c['name'], parameters=c['parameters'], buffer_init=c['buffer_init']) for c in selected])

    def test_matrix_dry_run_all_targets_and_kernels(self):
        for name in ('ssh', 'rsync'):
            self.mock(name, 'raise RuntimeError("Network must not be used")\n')
        for board, memory in self.targets:
            for kernel in ('memory_benchmark', 'memory_probe_single'):
                with self.subTest(board=board, memory=memory, kernel=kernel):
                    self.bundle(board, memory, kernel, mapped=True)
                    result = self.local('run', '--matrix', str(self.matrix), '--node', 'fpga', '--booking', 'test', '--dry-run')
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn('--matrix-json', result.stdout)
                    plan = self.plan(board, memory, kernel)
                    for case in plan['cases']:
                        self.assertIn(case['case_name'], result.stdout)
        self.assertFalse((self.root / 'store').exists())

    def test_matrix_rejects_bad_filters_targets_and_options_before_transport(self):
        for name in ('ssh', 'rsync'):
            self.mock(name, 'raise RuntimeError("Network must not be used")\n')
        self.bundle('xcu55c', 'hbm', 'memory_benchmark')
        for cases in ('unknown', 'memory_probe_single', 'memory_benchmark_chase,memory_benchmark_chase'):
            result = self.local('run', '--matrix', str(self.matrix), '--cases', cases, '--node', 'fpga', '--booking', 'test', '--dry-run')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('bundle-incompatible', result.stderr)
        for board, memory in (('xcu55c', 'ddr'), ('xcu250', 'hbm')):
            self.bundle(board, memory, 'memory_benchmark')
            result = self.local('run', '--matrix', str(self.matrix), '--node', 'fpga', '--booking', 'test', '--dry-run')
            self.assertNotEqual(result.returncode, 0)
        self.bundle('xcu55c', 'hbm', 'memory_benchmark')
        result = self.local('run', '--matrix', str(self.matrix), '--cases', 'memory_benchmark_chase', '--node', 'fpga', '--booking', 'test', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('memory_benchmark_repeat', result.stdout)
        for action, extra in (('trace', ['--matrix', str(self.matrix)]), ('run', ['--cases', 'unknown']),
                              ('run', ['--matrix', str(self.matrix), '--extra-args', 'unexpected'])):
            self.assertNotEqual(self.local(action, '--node', 'fpga', '--booking', 'test', *extra).returncode, 0)

    def test_node_matrix_all_targets_and_kernels(self):
        self.install_host()
        for index, (board, memory) in enumerate(self.targets):
            for kernel in ('memory_benchmark', 'memory_probe_single'):
                self.bundle(board, memory, kernel)
                plan = self.plan(board, memory, kernel)
                out = self.root / ('node-' + str(index) + kernel)
                result = self.node('exec', '--action', 'run', '--staged', str(self.build), '--out', str(out), '--matrix-json', json.dumps(plan))
                self.assertEqual(result.returncode, 0, result.stderr)
                with (out / 'case_metrics.tsv').open() as stream:
                    rows = list(csv.DictReader(stream, delimiter='\t'))
                self.assertEqual([r['case_name'] for r in rows], [c['case_name'] for c in plan['cases']])
                self.assertTrue(all(r['status'] == 'PASS' and r['dram_reads'] == '' and r['dram_writes'] == '' and float(r['exec_time_s']) >= 0 for r in rows))
                receipt = json.loads((out / 'node_receipt.json').read_text())
                self.assertEqual(receipt['matrix_id'], 'calibration_matrix_v1')
                self.assertAlmostEqual(receipt['exec_s'], sum(float(r['exec_time_s']) for r in rows))
                self.assertGreaterEqual(receipt['program_s'], 0)
                measurement = json.loads(rows[0]['extra_json'])['measurement']
                self.assertIn('pre-programmed before the case loop', measurement)
                self.assertIn('timing.program_time_s', measurement)
                self.assertIn('timing.host_build_time_s', measurement)

    def test_program_after_build_before_cases_and_separate_timing(self):
        for fallback in (False, True):
            with self.subTest(xbutil_fallback=fallback):
                if fallback:
                    (self.bin / 'xrt-smi').rename(self.bin / 'xbutil')
                self.bundle('xcu55c', 'hbm', 'memory_benchmark')
                self.install_host()
                (self.build / 'host').unlink()
                (self.build / 'build.py').write_text(
                    'import os, shutil\n'
                    'with open(os.environ["CALL_LOG"], "a") as log: log.write("host-build\\n")\n'
                    'shutil.copy2(' + repr(str(self.bin / 'host')) + ', "host")\n')
                self.env['PROGRAM_DELAY'] = '0.15'
                (self.root / 'calls').write_text('')
                out = self.root / ('program-' + str(fallback))
                plan = self.plan('xcu55c', 'hbm', 'memory_benchmark')
                result = self.node('exec', '--action', 'run', '--staged', str(self.build),
                                   '--out', str(out), '--matrix-json', json.dumps(plan))
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = (self.root / 'calls').read_text()
                program = ' program --device 0000:01:00.1 --user fpga_kernel.xclbin'
                self.assertEqual(calls.count(program), 1)
                self.assertLess(calls.index(' reset -d '), calls.index('host-build'))
                self.assertLess(calls.index('host-build'), calls.index(program))
                self.assertLess(calls.index(program), calls.index('host-case'))
                self.assertEqual(calls.count('host-case'), len(plan['cases']))
                receipt = json.loads((out / 'node_receipt.json').read_text())
                with (out / 'case_metrics.tsv').open() as stream:
                    rows = list(csv.DictReader(stream, delimiter='\t'))
                self.assertGreaterEqual(receipt['program_s'], .15)
                self.assertAlmostEqual(receipt['exec_s'], sum(float(r['exec_time_s']) for r in rows))
                self.assertGreaterEqual(receipt['total_node_s'],
                    receipt['program_s'] + receipt['host_build_s'] + receipt['exec_s'])
                self.assertTrue((out / 'program.log').is_file())

    def test_program_failure_registered_before_any_case(self):
        self.transport()
        self.bundle('xcu55c', 'hbm', 'memory_benchmark')
        self.install_host()
        self.env['PROGRAM_EXIT'] = '1'
        result = self.local('run', '--matrix', str(self.matrix), '--node', 'fpga',
                            '--booking', 'test', '--no-reset', '--no-ledger')
        self.assertNotEqual(result.returncode, 0)
        entry = next((self.root / 'store/hw_runs').iterdir())
        manifest = json.loads((entry / 'manifest.json').read_text())
        receipt = json.loads((entry / 'node_receipt.json').read_text())
        self.assertNotEqual(manifest['exit_code'], 0)
        self.assertEqual(manifest['cases_passed'], 0)
        self.assertFalse(manifest['reset_performed'])
        self.assertEqual(manifest['timing']['exec_time_s'], 0)
        self.assertEqual(manifest['timing']['program_time_s'], receipt['program_s'])
        self.assertGreaterEqual(receipt['program_s'], 0)
        self.assertIn('program', (entry / 'error.log').read_text())
        self.assertNotIn('host-case', (self.root / 'calls').read_text())
        with (entry / 'case_metrics.tsv').open() as stream:
            rows = list(csv.DictReader(stream, delimiter='\t'))
        self.assertEqual(len(rows), 7)
        self.assertTrue(all(r['status'] == 'FAIL' and r['exec_time_s'] == '' for r in rows))

    def test_matrix_transport_catalog_provenance(self):
        import sqlite3
        self.transport()
        self.bundle('xcu55c', 'hbm', 'memory_benchmark')
        self.install_host()
        result = self.local('run', '--matrix', str(self.matrix), '--cases', 'memory_benchmark_chase',
                            '--node', 'fpga', '--booking', 'test', '--no-ledger')
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = next((self.root / 'store/hw_runs').iterdir())
        manifest = json.loads((entry / 'manifest.json').read_text())
        self.assertEqual(manifest['build_id'], 'matrix-build')
        self.assertEqual(manifest['matrix_id'], 'calibration_matrix_v1')
        self.assertEqual(manifest['selected_cases'], ['memory_benchmark_chase'])
        self.assertEqual((manifest['cases_total'], manifest['cases_passed']), (1, 1))
        self.assertGreaterEqual(manifest['timing']['exec_time_s'], 0)
        self.assertGreaterEqual(manifest['timing']['program_time_s'], 0)
        self.assertGreaterEqual(manifest['timing']['total_time_s'],
            manifest['timing']['program_time_s'] + manifest['timing']['exec_time_s'])
        with sqlite3.connect(str(self.root / 'store/catalog.sqlite')) as db:
            self.assertEqual(db.execute('select program_time_s from hw_runs').fetchone()[0],
                             manifest['timing']['program_time_s'])
            self.assertEqual(db.execute('select build_id from hw_runs').fetchone()[0], 'matrix-build')
            self.assertEqual(db.execute('select case_name from case_metrics').fetchone()[0], 'memory_benchmark_chase')

    def test_node_bad_plan_does_not_reset_or_launch(self):
        self.install_host()
        self.bundle('xcu55c', 'hbm', 'memory_benchmark')
        plan = self.plan('xcu280', 'ddr', 'memory_benchmark')
        out = self.root / 'bad-plan'
        result = self.node('exec', '--action', 'run', '--staged', str(self.build), '--out', str(out), '--matrix-json', json.dumps(plan))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(json.loads((out / 'node_receipt.json').read_text())['reset_performed'])
        self.assertFalse((out / 'payload').exists())

    def test_failed_matrix_run_registers_without_invented_measurements(self):
        self.transport()
        self.bundle('xcu280', 'ddr', 'memory_benchmark')
        self.install_host(fail=True)
        result = self.local('run', '--matrix', str(self.matrix), '--node', 'fpga', '--booking', 'test', '--no-ledger')
        self.assertNotEqual(result.returncode, 0)
        entry = next((self.root / 'store/hw_runs').iterdir())
        manifest = json.loads((entry / 'manifest.json').read_text())
        self.assertEqual((manifest['cases_total'], manifest['cases_passed']), (7, 0))
        with (entry / 'case_metrics.tsv').open() as stream:
            rows = list(csv.DictReader(stream, delimiter='\t'))
        self.assertEqual([r['case_name'] for r in rows], manifest['selected_cases'])
        self.assertTrue(all(r['status'] == 'FAIL' and r['core_cycles'] == '' and r['dram_reads'] == '' for r in rows))
        self.assertGreaterEqual(float(rows[0]['exec_time_s']), 0)
        self.assertTrue(all(r['exec_time_s'] == '' for r in rows[1:]))

    def test_probe_transport_and_raw_bundle_case_detection(self):
        self.transport()
        self.bundle('xcu250', 'ddr', 'memory_probe_single', mapped=True)
        data = json.loads((self.build / 'manifest.json').read_text())
        data['case'] = data.pop('kernel')
        (self.build / 'manifest.json').write_text(json.dumps(data))
        self.install_host()
        result = self.local('run', '--matrix', str(self.matrix), '--node', 'fpga', '--booking', 'test', '--no-ledger')
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = next((self.root / 'store/hw_runs').iterdir())
        manifest = json.loads((entry / 'manifest.json').read_text())
        self.assertEqual((manifest['board'], manifest['memory'], manifest['build_id']), ('xcu250', 'ddr', 'matrix-build'))
        self.assertEqual(manifest['selected_cases'], ['memory_probe_single'])
        self.assertEqual(manifest['cases_passed'], 1)

    def test_node_rejects_host_parameter_mismatch(self):
        self.bundle('xcu55c', 'hbm', 'memory_benchmark')
        self.install_host()
        host = self.build / 'host'
        host.write_text(host.read_text().replace('seed=seed', 'seed=0'))
        plan = self.plan('xcu55c', 'hbm', 'memory_benchmark')
        out = self.root / 'host-mismatch'
        result = self.node('exec', '--action', 'run', '--staged', str(self.build), '--out', str(out), '--matrix-json', json.dumps(plan))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('parameters/status mismatch', (out / 'error.log').read_text())
        with (out / 'case_metrics.tsv').open() as stream:
            self.assertEqual(next(csv.DictReader(stream, delimiter='\t'))['status'], 'FAIL')

    def test_python38_syntax(self):
        for path in (ROOT / 'scripts/hacc_run.py', Path(__file__)):
            ast.parse(path.read_text(), feature_version=(3, 8))
        embedded = RUNNER.read_text().split("<<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
        ast.parse(embedded, feature_version=(3, 8))
