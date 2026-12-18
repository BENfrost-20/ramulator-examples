"""Offline HACC CLI tests: all vendor and transport commands are doubles."""
import json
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
