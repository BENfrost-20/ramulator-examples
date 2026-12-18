import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class CheckEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        scripts = self.root / 'scripts'
        scripts.mkdir()
        shutil.copyfile(ROOT / 'scripts/00_check_env.sh', scripts / '00_check_env.sh')
        (self.root / 'fpga').mkdir()
        shutil.copyfile(ROOT / 'fpga/toolchain.json', self.root / 'fpga/toolchain.json')
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name, target in [('python3', sys.executable), ('dirname', shutil.which('dirname'))]:
            (self.bin / name).symlink_to(target)
        self.pin = json.loads((self.root / 'fpga/toolchain.json').read_text())
        self.ram = self.root / 'ramulator'
        (self.ram / 'lib').mkdir(parents=True)
        self.env = dict(os.environ, PATH=str(self.bin), RAMULATOR2_DIR=str(self.ram))
        for key in ('FPGA_RAMULATOR_RECEIPT', 'RAMULATOR2_LIBDIR'):
            self.env.pop(key, None)

    def mock_install(self, bambu=None, ramulator=None):
        for name, banner in [('bambu', 'Revision ' + (bambu or self.pin['bambu']['revision'])),
                             ('verilator', 'Verilator mock')]:
            path = self.bin / name
            path.write_text('#!/bin/sh\necho "' + banner + '"\n')
            path.chmod(0o755)
        data = b'offline mock library'
        (self.ram / 'lib/libramulator.so').write_bytes(data)
        receipt = dict(self.pin['ramulator2'], revision=ramulator or self.pin['ramulator2']['revision'],
                       library_sha256=hashlib.sha256(data).hexdigest(), build_evidence='offline fixture')
        (self.ram / 'ramulator-receipt.json').write_text(json.dumps(receipt))

    def run_check(self, *args):
        return subprocess.run(['/bin/bash', str(self.root / 'scripts/00_check_env.sh'), *args],
                              env=self.env, text=True, capture_output=True)

    def test_require_sim_missing(self):
        result = self.run_check('--require-sim')
        self.assertNotEqual(result.returncode, 0)
        for message in ('bambu not found', 'verilator not found', 'no Ramulator shared library'):
            self.assertIn(message, result.stderr)

    def test_thesis_store_environment(self):
        store = self.root / 'external-store'
        self.env['THESIS_STORE'] = str(store)
        for exists in (False, True):
            if exists:
                store.mkdir()
            result = self.run_check()
            self.assertEqual(result.returncode, 0, result.stderr)
            env = json.loads(result.stdout)['env']
            self.assertEqual(env['THESIS_STORE'], str(store))
            self.assertEqual(env['thesis_store_exists'], exists)
            self.assertNotIn('RESULTS_DIR', env)
            self.assertNotIn('results_dir_exists', env)
        self.env.pop('THESIS_STORE')
        self.env['HOME'] = str(self.root)
        env = json.loads(self.run_check().stdout)['env']
        self.assertEqual(env['THESIS_STORE'], str(self.root / 'thesis-store'))
        self.assertFalse(env['thesis_store_exists'])

    def test_strict_matching(self):
        self.mock_install()
        result = self.run_check('--strict-pin', '--require-sim')
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ('bambu', 'ramulator2'):
            info = json.loads(result.stdout)['tools'][name]
            self.assertTrue(info['matches_pin'])
            self.assertEqual(info['revision'], info['pinned_revision'])

    def test_bambu_mismatch(self):
        self.mock_install(bambu='a' * 40)
        result = self.run_check('--strict-pin')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('bambu revision', result.stderr)

    def test_ramulator_mismatch(self):
        self.mock_install(ramulator='a' * 40)
        result = self.run_check('--strict-pin')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Ramulator', result.stderr)

    def test_receipt_missing(self):
        self.mock_install()
        (self.ram / 'ramulator-receipt.json').unlink()
        result = self.run_check('--strict-pin')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('receipt missing or unreadable', result.stderr)

    def test_receipt_unreadable_or_without_revision(self):
        self.mock_install()
        for content in ('not JSON', '{}'):
            with self.subTest(content=content):
                (self.ram / 'ramulator-receipt.json').write_text(content)
                result = self.run_check('--strict-pin')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('receipt missing or unreadable', result.stderr)

    def test_override_and_hash_enforcement(self):
        self.mock_install()
        for name, key in [('bambu', 'binary_sha256'), ('ramulator2', 'library_sha256')]:
            with self.subTest(name=name):
                pin = json.loads(json.dumps(self.pin))
                pin[name][key] = '0' * 64
                path = self.root / 'override.json'
                path.write_text(json.dumps(pin))
                result = self.run_check('--pin-file', str(path))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name + ' SHA256', result.stderr)


if __name__ == '__main__':
    unittest.main()
