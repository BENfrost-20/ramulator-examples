"""Offline vendor runner acceptance tests."""
import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location('run_vcs', Path(__file__).resolve().parents[1] / 'run_vcs.py')
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.export = self.root / 'input'
        self.export.mkdir()
        for phase in ('compile', 'elaborate', 'simulate'):
            (self.export / (phase + '.sh')).write_text('#!/bin/bash\n')
        self.lib = self.root / 'lib'
        self.lib.mkdir()
        (self.lib / 'synopsys_sim.setup').write_text('WORK > DEFAULT\n')
        self.args = ['--board', 'xcu55c', '--memory', 'hbm', '--case', 'probe',
                     '--mode', 'export-dir', '--export-dir', str(self.export),
                     '--simlib', str(self.lib), '--store', str(self.root / 'store'),
                     '--work-root', str(self.root / 'work'), '--skip-pin-check']

    def test_validation(self):
        for extra in (['--board', 'xcu250'], ['--memory', 'ddr'],
                      ['--store', str(runner.ROOT)], ['--work-root', str(runner.ROOT)],
                      ['--simlib', str(self.root / 'missing')]):
            with self.subTest(extra=extra):
                self.assertEqual(runner.main(self.args + extra), 2)
        with self.assertRaises(ValueError):
            runner.resolve(runner.parser().parse_args(['--board', 'xcu280', '--memory', 'hbm', '--case', 'x', '--mode', 'export-dir']))
        with self.assertRaises(SystemExit):
            runner.parser().parse_args(['--board', 'invalid'])

    def test_dry_run(self):
        self.assertEqual(runner.main(self.args + ['--dry-run']), 0)
        self.assertFalse((self.root / 'store').exists())
        self.assertFalse((self.root / 'work').exists())

    def run_mock(self, fail=False):
        def execute(command, cwd, log, env, timeout):
            log.write_text('mock phase\n')
            (cwd / 'csrc').mkdir(exist_ok=True)
            (cwd / 'simv.daidir').mkdir(exist_ok=True)
            (cwd / 'simv').write_text('heavy')
            if command[-1] == 'simulate.sh':
                if fail:
                    return 7
                (cwd / 'vcs-results.jsonl').write_text(json.dumps(dict(case='probe', functional_status='pass', core_cycles=12, drain_cycles=3, axi_reads=2, axi_writes=1)) + '\n')
            return 0
        with mock.patch.object(runner, 'identity', return_value='mock-version'), mock.patch.object(runner, 'execute', side_effect=execute):
            code = runner.main(self.args)
        entry = next((self.root / 'store/vendor_sims').iterdir())
        manifest = json.loads((entry / 'manifest.json').read_text())
        with sqlite3.connect(str(self.root / 'store/catalog.sqlite')) as db:
            self.assertEqual(db.execute('select count(*) from vendor_sims').fetchone()[0], 1)
        self.assertFalse((entry / 'csrc').exists())
        self.assertFalse((entry / 'simv.daidir').exists())
        self.assertFalse((entry / 'simv').exists())
        for name in ('compile.log', 'elaborate.log', 'simulate.log', 'vcs.log'):
            self.assertTrue((entry / name).is_file())
        return code, entry, manifest

    def test_success(self):
        code, entry, manifest = self.run_mock()
        self.assertEqual(code, 0)
        self.assertEqual(manifest['core_cycles'], 12)
        self.assertEqual(manifest['drain_cycles'], 3)
        self.assertTrue((entry / 'results.jsonl').is_file())
        for key in ('compile_time_s', 'elab_time_s', 'sim_time_s', 'total_time_s'):
            self.assertGreaterEqual(manifest['timing'][key], 0)
        self.assertEqual(manifest['timing']['jobs'], runner.parser().parse_args(self.args).jobs)
        row = json.loads((entry / 'results.jsonl').read_text())
        self.assertEqual((row['axi_reads'], row['axi_writes']), (2, 1))

    def test_failure_registered(self):
        code, entry, manifest = self.run_mock(fail=True)
        self.assertEqual(code, 7)
        self.assertEqual(manifest['status'], 'failed')
