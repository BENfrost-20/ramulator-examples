"""Offline CLI, protocol, oracle and build-once evidence contracts."""
import contextlib
import csv
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from scripts import run_calibration as calibration
from scripts import kernel_verilator as runner
from test_export_vcs_kernel import prepared_fixture

ROOT = Path(__file__).resolve().parents[2]


class KernelVerilatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.prepared = self.root / 'prepared'
        prepared_fixture(self.prepared)
        for name in ('control.sv', 'drain.sv', 'panda_libtech.v'):
            if not (self.prepared / name).exists():
                (self.prepared / name).write_text('// offline fixture\n')
        self.config = self.root / 'memory.yaml'
        self.config.write_text('MemorySystem: {}\n')
        self.args = ['--board', 'xcu280', '--memory', 'hbm', '--mode', 'kernel-verilator',
                     '--prepared', str(self.prepared), '--config', str(self.config),
                     '--store', str(self.root / 'store'), '--work-root', str(self.root / 'work'),
                     '--no-vcd']

    def test_cli_and_dry_run_all_targets(self):
        for board, memory in (('xcu55c', 'hbm'), ('xcu280', 'hbm'), ('xcu280', 'ddr'), ('xcu250', 'ddr')):
            args = list(self.args)
            args[1], args[3] = board, memory
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(calibration.main(args + ['--dry-run']), 0)
            plan = json.loads(output.getvalue())
            self.assertEqual(plan['mode'], 'kernel-verilator')
            self.assertEqual(len(plan['cases']), 7)
            self.assertEqual(plan['bridge_latency_cycles'], 0)
            self.assertEqual(plan['build_reuse'], 'once_per_run')
            self.assertIn('--build', plan['command'])
        self.assertFalse((self.root / 'work').exists())
        self.assertFalse((self.root / 'store').exists())
        mdpi = calibration.arguments(self.args[:4] + ['--config', str(self.config)])[0]
        self.assertEqual(mdpi.mode, 'bambu-mdpi')
        for extra in (['--bridge-latency-cycles', '-1'], ['--bridge-latency-cycles', '1.5'],
                      ['--prepared', str(self.root / 'missing')], ['--mode', 'bambu-mdpi'],
                      ['--cases', 'memory_probe_single']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                calibration.arguments(self.args + extra)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            calibration.arguments(self.args[:4] + ['--mode', 'kernel-verilator'])

    def test_detach_uses_existing_environment_safe_wrapper(self):
        with mock.patch('scripts.detached.launch', return_value=0) as launch:
            self.assertEqual(calibration.main(self.args + ['--detach', '--session', 'kernel-offline']), 0)
        self.assertEqual(launch.call_args.args[1], '03_run_calibration.sh')
        self.assertIn('--mode', launch.call_args.args[2])
        self.assertEqual(launch.call_args.args[-1], 'kernel-offline')

    def test_build_once_metrics_and_provenance(self):
        library = self.root / 'lib/libramulator.so'
        library.parent.mkdir()
        library.write_bytes(b'offline verified library')
        calls = []
        def launch(command, work, log, env, timeout):
            calls.append(command)
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text('offline fixture\n')
            if '--build' not in command:
                self.assertEqual(env['RAMULATOR_OVERRIDE_CHANNELS'], '0')
                self.assertEqual(Path(env['RAMULATOR2_CONFIG']).read_bytes(), self.config.read_bytes())
                self.assertEqual(env['LD_LIBRARY_PATH'].split(os.pathsep)[0], str(library.parent))
                (work / 'result.json').write_text(json.dumps(dict(status='PASS', functional_status='pass',
                    core_cycles=20, drain_cycles=21, axi_reads=128, axi_writes=0, dram_reads=128,
                    dram_writes=0, checksum=3637153849, dram_ticks=300)))
            return 0
        with mock.patch('tools.ramulator.verify_install', return_value=(library, {'revision': 'offline', 'library_sha256': runner.sha(library)})), \
             mock.patch('tools.execution.launch', side_effect=launch), \
             mock.patch.object(runner.subprocess, 'check_output', return_value='Verilator offline'), \
             mock.patch.object(runner.shutil, 'which', return_value=shutil.which('python3')), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(calibration.main(self.args + ['--bridge-latency-cycles', '3']), 0)
        self.assertEqual(sum('--build' in cmd for cmd in calls), 1)
        self.assertEqual(len(calls), 8)
        entry = next((self.root / 'store/sim_runs').iterdir())
        manifest = json.loads((entry / 'manifest.json').read_text())
        self.assertEqual(manifest['cases_passed'], 7)
        self.assertEqual(manifest['bridge_latency_cycles'], 3)
        self.assertTrue(manifest['prepared_rtl_sha256'])
        self.assertEqual(manifest['yaml_sha256'], runner.sha(self.config))
        self.assertGreaterEqual(manifest['timing']['build_time_s'], 0)
        self.assertGreaterEqual(manifest['timing']['exec_time_s'], 0)
        with (entry / 'case_metrics.tsv').open() as stream:
            rows = list(csv.DictReader(stream, delimiter='\t'))
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows[0]['drain_cycles'], '21')
        extra = json.loads(rows[0]['extra_json'])
        self.assertEqual(extra['axi_reads'], 128)
        self.assertIn('ramulator', extra)
        self.assertIn('verilator', extra)
        self.assertIn('measurement', extra)
        self.assertNotEqual(rows[0]['build_time_s'], '')
        self.assertNotEqual(rows[0]['exec_time_s'], '')
        for result in ({}, dict(status='PASS', functional_status='pass', core_cycles=1, drain_cycles=2, dram_ticks=0)):
            with self.assertRaises(ValueError):
                runner.validate_result(result)

    def test_build_and_simulator_failures_are_recorded(self):
        library = self.root / 'libramulator.so'
        library.write_bytes(b'offline')
        for failure in ('build-timeout', 'simulator-error', 'zero-dram-ticks'):
            calls = []
            def launch(command, work, log, env, timeout):
                calls.append(command)
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text('offline failure fixture\n')
                if '--build' in command:
                    return None if failure == 'build-timeout' else 0
                if failure == 'simulator-error':
                    return 1
                (work / 'result.json').write_text(json.dumps(dict(status='PASS', functional_status='pass',
                    core_cycles=12, drain_cycles=13, dram_ticks=0)))
                return 0
            with self.subTest(failure=failure), \
                 mock.patch('tools.ramulator.verify_install', return_value=(library, {'revision': 'offline'})), \
                 mock.patch('tools.execution.launch', side_effect=launch), \
                 mock.patch.object(runner.subprocess, 'check_output', return_value='Verilator offline'), \
                 mock.patch.object(runner.shutil, 'which', return_value=shutil.which('python3')), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(calibration.main(self.args + ['--cases', 'memory_benchmark_repeat',
                                                               '--tag', failure]), 1)
            self.assertEqual(len(calls), 1 if failure == 'build-timeout' else 2)
        for entry in (self.root / 'store/sim_runs').iterdir():
            manifest = json.loads((entry / 'manifest.json').read_text())
            self.assertEqual(manifest['cases_passed'], 0)
            metrics = json.loads((entry / 'cases/memory_benchmark_repeat/metrics.json').read_text())
            self.assertEqual(metrics['status'], 'FAIL')
            self.assertTrue(json.loads(metrics['extra_json'])['error'])

    def test_native_oracle_and_axi_protocol(self):
        binary = self.root / 'native-test'
        subprocess.run(['c++', '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unknown-pragmas',
                        '-I' + str(ROOT / 'scripts/verilator_ramulator'),
                        '-I' + str(ROOT / 'fpga/calibration/benchmark'),
                        str(ROOT / 'scripts/verilator_ramulator/test_model.cpp'), '-o', str(binary)], check=True)
        result = subprocess.check_output([str(binary)], text=True)
        self.assertIn('PASS', result)


if __name__ == '__main__':
    unittest.main()
