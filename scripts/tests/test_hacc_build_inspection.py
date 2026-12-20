"""Portable HACC inspection and staging without local XRT vendor tools."""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
INFO = 'Platform VBNV: test_shell\nUUID (IINTF): abcd-1234\n'


class PortableBuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name, target in [('python3', sys.executable), ('bash', '/bin/bash'), ('dirname', '/usr/bin/dirname')]:
            (self.bin / name).symlink_to(target)
        self.build = self.root / 'store/builds/portable-build'
        self.build.mkdir(parents=True)
        self.metadata = dict(board='xcu280', memory='hbm', kernel='memory_benchmark', tool_release='2022.2')
        (self.build / 'manifest.json').write_text(json.dumps(self.metadata))
        (self.build / 'fpga_kernel.xclbin').write_bytes(b'offline xclbin')
        self.env = dict(PATH=str(self.bin), HACC_XRT_ROOT=str(self.root / 'no-xrt'),
                        HACC_USER='testaccount', HACC_DOMAIN='example.invalid', HACC_BUILD_NODE='build',
                        HACC_REMOTE_WORK='hacc-workspace')

    def inspect(self):
        return subprocess.run(['/bin/bash', str(ROOT / 'scripts/hacc_node_runner.sh'),
                               'inspect-build', str(self.build)], env=self.env,
                              text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def xrt216(self, interface_uuids=None, duplicate=False):
        shell = 'xilinx_u280_gen3x16_xdma_base_1'
        devices = []
        for bdf, vbnv in [('0000:65:00.1', 'xilinx_u250_gen3x16_xdma_base_1'),
                          ('0000:af:00.1', shell)]:
            region = dict(vbnv=vbnv, logic_uuid='283BAB8F-1234')
            if interface_uuids is not None:
                region['interface_uuids'] = interface_uuids
            devices.append(dict(bdf=bdf, device_status='HEALTHY',
                                platforms=[dict(static_region=region)]))
        if duplicate:
            devices.append(dict(devices[1], bdf='0000:bf:00.1'))
        fixture = self.root / 'xrt216.json'
        fixture.write_text(json.dumps(dict(devices=devices)))
        tool = self.bin / 'xbutil'
        tool.write_text('#!' + sys.executable + '\n' +
                        'import json, sys\nfrom pathlib import Path\n' +
                        'args = sys.argv[1:]\n' +
                        'if "--version" in args: print("XRT 2.16.204")\n' +
                        'elif "reset" in args: print("--force")\n' +
                        'else:\n' +
                        '    data = json.loads(Path(' + repr(str(fixture)) + ').read_text())\n' +
                        '    if "-d" in args:\n' +
                        '        data["devices"] = [d for d in data["devices"] if d["bdf"] == args[args.index("-d") + 1]]\n' +
                        '    print(json.dumps(data))\n')
        tool.chmod(0o755)
        metadata = dict(self.metadata, platform_shell=shell, interface_uuid='abcd1234')
        (self.build / 'manifest.json').write_text(json.dumps(metadata))

    def node(self, *args):
        return subprocess.run(['/bin/bash', str(ROOT / 'scripts/hacc_node_runner.sh')] + list(args),
                              env=self.env, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=10)

    def test_xrt216_select_unique_shell_without_interface_uuid(self):
        self.xrt216()
        inventory = self.node('inventory')
        self.assertEqual(inventory.returncode, 0, inventory.stderr)
        cards = json.loads(inventory.stdout)['cards']
        self.assertEqual([c['interface_uuid'] for c in cards], ['', ''])
        self.assertEqual([c['status'] for c in cards], ['healthy', 'healthy'])
        result = self.node('select-bdf', str(self.build))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '0000:af:00.1')
        self.assertNotEqual(self.node('select-bdf', str(self.build), '--bdf', '0000:65:00.1').returncode, 0)
        self.xrt216(duplicate=True)
        self.assertNotEqual(self.node('select-bdf', str(self.build)).returncode, 0)
        result = self.node('select-bdf', str(self.build), '--bdf', '0000:af:00.1')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_xrt216_interface_uuid_list_and_mismatch(self):
        self.xrt216(interface_uuids=['', 'ABCD-1234', 'other'])
        result = self.node('select-bdf', str(self.build))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '0000:af:00.1')
        self.xrt216(interface_uuids=['', 'mismatched', 'abcd1234'])
        result = self.node('select-bdf', str(self.build))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Expected unique matching card', result.stderr)

    def test_xrt216_reset_accepts_healthy(self):
        self.xrt216()
        result = self.node('reset', '--bdf', '0000:af:00.1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreaterEqual(json.loads(result.stdout)['reset_s'], 0)

    def bundle(self, manifest=None, report=True):
        with tarfile.open(self.build / 'hacc-bundle.tar.gz', 'w:gz') as archive:
            files = {'manifest.json': json.dumps(manifest or self.metadata), 'fpga_kernel.xclbin': 'offline'}
            if report:
                files['timing/xclbin-info.txt'] = INFO
            for name, text in files.items():
                data = text.encode()
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))

    def assert_metadata(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        metadata = json.loads(result.stdout)
        self.assertEqual(metadata['platform_shell'], 'test_shell')
        self.assertEqual(metadata['interface_uuid'], 'abcd1234')
        self.assertEqual(metadata['memory'], 'hbm')

    def test_saved_report_without_xclbinutil(self):
        self.assertIsNone(shutil.which('xclbinutil', path=self.env['PATH']))
        for name in ('timing/xclbin-info.txt', 'xclbin-info.txt'):
            with self.subTest(name=name):
                report = self.build / name
                report.parent.mkdir(exist_ok=True)
                report.write_text(INFO)
                self.assert_metadata(self.inspect())
                report.unlink()

    def test_bundle_report_or_manifest_without_xclbinutil(self):
        self.bundle()
        self.assert_metadata(self.inspect())
        complete = dict(self.metadata, platform_receipt_shell='test_shell', xclbin={'interface_uuid': 'abcd-1234'})
        self.bundle(complete, report=False)
        self.assert_metadata(self.inspect())
        self.assertFalse((self.build / 'timing').exists())

    def test_missing_metadata_fails_clearly_and_tool_is_last_fallback(self):
        result = self.inspect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('provide timing/xclbin-info.txt', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        tool = self.bin / 'xclbinutil'
        tool.write_text('#!' + sys.executable + '\nprint(' + repr(INFO) + ')\n')
        tool.chmod(0o755)
        self.assert_metadata(self.inspect())
        tool.write_text('#!' + sys.executable + '\nraise RuntimeError("Must not run when a report exists")\n')
        (self.build / 'xclbin-info.txt').write_text(INFO)
        self.assert_metadata(self.inspect())

    def test_stage_and_run_store_directory_use_portable_archive_in_dry_run(self):
        self.bundle()
        for action in ('stage', 'run'):
            args = ['/bin/bash', str(ROOT / 'scripts/hacc_run.sh'), action,
                    '--remotes-env', str(self.root / 'absent'), '--store', str(self.root / 'store'),
                    '--build', 'portable-build', '--dry-run']
            if action == 'run':
                args += ['--node', 'fpga', '--booking', 'offline']
            result = subprocess.run(args, env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('/staged/portable-build', result.stdout)
            self.assertNotIn('/staged/hacc-bundle', result.stdout)
            self.assertIn('/payload/', result.stdout)
        self.assertFalse((self.root / 'store/hw_runs').exists())
