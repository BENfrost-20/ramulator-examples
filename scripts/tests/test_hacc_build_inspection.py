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
