"""Offline vendor runner acceptance tests."""
import importlib.util
import csv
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

    def matrix_args(self):
        return self.args + ['--matrix', str(runner.ROOT / 'scripts/matrices/calibration_matrix.json'),
                            '--case', 'memory_benchmark_repeat']

    def test_supported_targets(self):
        for board, memory in [('xcu55c', 'hbm'), ('xcu280', 'hbm'),
                              ('xcu280', 'ddr'), ('xcu250', 'ddr')]:
            with self.subTest(board=board, memory=memory):
                runner.resolve(runner.parser().parse_args(self.args + ['--board', board, '--memory', memory]))

    def test_matrix_selection(self):
        args = self.matrix_args()
        selected = runner.resolve(runner.parser().parse_args(args))
        self.assertIsNotNone(selected)
        for extra in (['--case', 'missing'], ['--kernel', 'memory_probe_single'],
                      ['--cases', 'memory_benchmark_repeat']):
            self.assertEqual(runner.main(args + extra + ['--dry-run']), 2)

    def test_matrix_compile_once(self):
        args = self.args[:]
        index = args.index('--case')
        del args[index:index + 2]
        args += ['--matrix', str(runner.ROOT / 'scripts/matrices/calibration_matrix.json'),
                 '--kernel', 'memory_benchmark']
        calls = []
        identities = []

        def identity(command, env):
            identities.append(command)
            return 'mock-version'

        def execute(command, cwd, log, env, timeout):
            calls.append(command)
            self.assertEqual(env['VCS_TARGET_ARCH'], 'amd64')
            self.assertTrue(env['VCS_HOME'])
            log.write_text('mock phase\n')
            (cwd / 'csrc').mkdir(exist_ok=True)
            (cwd / 'simv.daidir').mkdir(exist_ok=True)
            (cwd / 'simv').write_text('heavy')
            if command[1] == 'simulate.sh':
                plusargs = dict(arg[1:].split('=', 1) for arg in command[2:])
                self.assertEqual(plusargs['KERNEL'], 'memory_benchmark')
                self.assertEqual(plusargs['WORDS'], '128')
                self.assertEqual(plusargs['OPS'], '128')
                result = dict(case=plusargs['CASE_NAME'], functional_status='pass',
                              core_cycles=12, drain_cycles=3, axi_reads=2, axi_writes=1)
                (cwd / plusargs['RESULTS_FILE']).write_text(json.dumps(result) + '\n')
            return 0

        with mock.patch.dict(runner.os.environ, {'VCS_TARGET_ARCH': 'amd64'}), \
                mock.patch.object(runner, 'identity', side_effect=identity), \
                mock.patch.object(runner, 'execute', side_effect=execute):
            self.assertEqual(runner.main(args), 0)
        self.assertEqual(sum(call[1] == 'compile.sh' for call in calls), 1)
        self.assertEqual(sum(call[1] == 'elaborate.sh' for call in calls), 1)
        self.assertEqual(sum(call[1] == 'simulate.sh' for call in calls), 7)
        self.assertTrue(any(command[-2:] == ['-full64', '-ID'] for command in identities))
        entry = next((self.root / 'store/vendor_sims').iterdir())
        results = [json.loads(line) for line in (entry / 'results.jsonl').read_text().splitlines()]
        matrix = json.loads((runner.ROOT / 'scripts/matrices/calibration_matrix.json').read_text())
        self.assertEqual([row['case'] for row in results],
                         [row['case_name'] for row in matrix['cases'] if row['kernel'] == 'memory_benchmark'])
        manifest = json.loads((entry / 'manifest.json').read_text())
        timing = manifest['timing']
        self.assertEqual(timing['build_time_s'], timing['compile_time_s'] + timing['elab_time_s'])
        self.assertEqual(timing['sim_time_s'], sum(row['sim_time_s'] for row in results))
        self.assertEqual(timing['exec_time_s'], timing['sim_time_s'])
        with (entry / 'case_metrics.tsv').open() as handle:
            metrics = list(csv.DictReader(handle, delimiter='\t'))
        self.assertEqual(len(metrics), 7)
        for metric, result in zip(metrics, results):
            self.assertEqual(float(metric['sim_time_s']), result['sim_time_s'])
            self.assertEqual(metric['status'], 'passed')
        for heavy in ('csrc', 'simv.daidir', 'simv'):
            self.assertFalse((entry / heavy).exists())
        with sqlite3.connect(str(self.root / 'store/catalog.sqlite')) as db:
            self.assertEqual(db.execute('select count(*) from vendor_sims').fetchone()[0], 1)
