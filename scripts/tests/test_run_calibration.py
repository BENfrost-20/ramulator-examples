import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from scripts import run_calibration as runner


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = self.root / 'config.yaml'
        self.config.write_text('MemorySystem: {}\n')
        self.argv = ['--board', 'xcu55c', '--memory', 'hbm', '--config', str(self.config),
                     '--store', str(self.root / 'store'), '--work-root', str(self.root / 'work')]

    def test_validation(self):
        for args in ([], ['--board', 'xcu55c'], ['--board', 'xcu55c', '--memory', 'ddr'],
                     ['--board', 'xcu280', '--memory', 'ddr'], self.argv + ['--case-file', str(self.root / 'missing')]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                runner.arguments(args)

    def test_dry(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(runner.main(self.argv + ['--dry-run']), 0)
        self.assertFalse((self.root / 'store').exists())
        self.assertFalse((self.root / 'work').exists())

    def run_mock(self, extra, failed=False):
        original = runner.subprocess.run
        def process(command, **kwargs):
            if '00_check_env.sh' in str(command):
                self.assertIn('--strict-pin', command)
                return type('Result', (), {'stdout': '{"repo":{"commit":"test"},"tools":{}}', 'returncode': 0})()
            self.assertIn('--no-ledger', command)
            return original(command, **kwargs)
        def case(c, a, profile, work, config):
            (work / 'obj_dir').mkdir()
            (work / 'obj_dir' / 'large.json').write_text('{}')
            (work / 'result.json').write_text('{}')
            if not a.no_vcd:
                (work / 'trace.vcd').write_text('$enddefinitions $end\n')
            return dict(status='FAIL' if failed else 'PASS', core_cycles=12, build_time_s=None, exec_time_s=None)
        with patch.object(runner.subprocess, 'run', side_effect=process), patch.object(runner, 'run_case', side_effect=case):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(runner.main(self.argv + extra), int(failed))
        entry = next((self.root / 'store' / 'sim_runs').iterdir())
        return entry, json.loads((entry / 'manifest.json').read_text())

    def test_default_vcd_and_catalog(self):
        entry, manifest = self.run_mock(['--hw-ref', 'paired-test', '--jobs', '3'])
        self.assertTrue(manifest['has_vcd'])
        self.assertEqual(manifest['hw_ref_id'], 'paired-test')
        self.assertEqual(manifest['timing']['jobs'], 3)
        self.assertTrue({'total_time_s', 'build_time_s', 'exec_time_s', 'phases_s'} <= manifest['timing'].keys())
        self.assertEqual(len(list((entry / 'waveforms').glob('*.vcd'))), 2)
        self.assertIn('.vcd', (entry / 'artifacts.tsv').read_text())
        self.assertFalse(list(entry.rglob('obj_dir')))
        self.assertEqual((entry / 'ramulator_config.yaml').read_bytes(), self.config.read_bytes())
        with sqlite3.connect(str(self.root / 'store' / 'catalog.sqlite')) as db:
            self.assertEqual(db.execute('select hw_ref_id from sim_runs').fetchone()[0], 'paired-test')

    def test_custom_no_vcd_partial(self):
        source = self.root / 'kernel.c'
        source.write_text('int kernel(int n) {return n;}\n')
        cases = self.root / 'cases.json'
        cases.write_text(json.dumps([dict(name='extra', source='kernel.c', entry='kernel', args={'n': '1'})]))
        entry, manifest = self.run_mock(['--case-file', str(cases), '--no-vcd'], failed=True)
        self.assertFalse(manifest['has_vcd'])
        self.assertEqual(manifest['cases_total'], 3)
        self.assertFalse((entry / 'waveforms').exists())


if __name__ == '__main__':
    unittest.main()
