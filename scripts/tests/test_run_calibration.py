import contextlib
import ast
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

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
        self.matrix = runner.ROOT / 'scripts/matrices/calibration_matrix.json'

    def test_matrix_selection_and_validation(self):
        a, cases, _ = runner.arguments(self.argv + ['--matrix', str(self.matrix)])
        self.assertEqual(len(cases), 8)
        self.assertEqual({c['parameters']['mode'] for c in cases[1:]}, set(range(7)))
        _, selected, _ = runner.arguments(self.argv + ['--matrix', str(self.matrix),
            '--cases', 'memory_benchmark_chase,memory_probe_single'])
        self.assertEqual([c['name'] for c in selected], ['memory_probe_single', 'memory_benchmark_chase'])
        for extra in (['--case-file', str(self.matrix)], ['--cases', 'unknown']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                runner.arguments(self.argv + ['--matrix', str(self.matrix)] + extra)
        data = json.loads(self.matrix.read_text())
        bad = self.root / 'bad.json'
        for mutate in (lambda d: d.update(supported_targets=['xcu250/ddr']),
                       lambda d: d['cases'][1]['parameters'].update(words=63),
                       lambda d: d['cases'][1]['parameters'].update(seed=True),
                       lambda d: d['cases'][1]['buffer_init'].update(discard_prefix_words=0)):
            changed = json.loads(json.dumps(data))
            mutate(changed)
            bad.write_text(json.dumps(changed))
            with self.assertRaises(ValueError):
                runner.load_matrix(bad, 'xcu55c', 'hbm')

    def test_benchmark_native_harness_and_xml_match_host(self):
        cases = runner.load_matrix(self.matrix, 'xcu55c', 'hbm')
        for case in cases[1:]:
            with self.subTest(case=case['name']):
                work = self.root / case['name']
                work.mkdir()
                wrapper = runner.benchmark_testbench(case, work)
                values = runner.benchmark_values(case['parameters'])
                # This independent comparison uses the real C initializer, including chase RNG consumption.
                text = wrapper.read_text().replace('  memcpy(actual+64, input+GUARD_WORDS,',
                    '  const uint32_t xml_data[] = ' + values['data'] + ';\n'
                    '  if (memcmp(xml_data,input+GUARD_WORDS,sizeof(xml_data))) abort();\n'
                    '  memcpy(actual+64, input+GUARD_WORDS,')
                wrapper.write_text(text)
                binary = work / 'check'
                subprocess.run(['cc', '-std=c11', '-O2', '-Wno-unknown-pragmas',
                    str(work / 'memory_benchmark.c'), str(wrapper), '-o', str(binary)], check=True)
                subprocess.run([str(binary)], check=True)

    def test_benchmark_run_opaque_timing_and_functional_checks(self):
        a, cases, profile = runner.arguments(self.argv + ['--matrix', str(self.matrix), '--no-vcd'])
        def launch(argv, work, log, env, timeout):
            self.assertIn('--generate-tb=' + str(work / 'benchmark_tb.c'), argv)
            self.assertIn('--simulate', argv)
            self.assertIn('--enable-ramulator', argv)
            self.assertIn('--simulator=VERILATOR', argv)
            self.assertIn('--output-directory=output', argv)
            self.assertIn('-v5', argv)
            self.assertIn('--generate-interface=INFER', argv)
            self.assertIn('--memory-allocation-policy=NO_BRAM', argv)
            self.assertEqual(env['RAMULATOR2_CONFIG'], str(work / 'snapshot/config.yaml'))
            self.assertEqual(Path(env['RAMULATOR2_CONFIG']).read_bytes(), self.config.read_bytes())
            self.assertEqual(env['RAMULATOR_OVERRIDE_CHANNELS'], '0')
            self.assertEqual(env['RAMULATOR2_DIR'], str(self.root))
            self.assertEqual(env['RAMULATOR2_LIBDIR'], str(self.root))
            self.assertEqual(env['LD_LIBRARY_PATH'].split(os.pathsep)[0], str(self.root))
            self.assertNotIn('OUT_LVL', env)
            self.assertEqual(env['J'], str(a.jobs))
            (work / 'output').mkdir()
            (work / 'output/bambu_results.xml').write_text(
                '<results><timing><simulation return_value="0"><run>12</run></simulation></timing></results>')
            log.write_text('Ramulator2 successfully initialized for interface 0\n'
                           '[MDPI-MEMORY] ID=0,CYCLES=12,DRAM_TICKS=9,READS=0,COMPLETED=0,WRITES=5,TIMEBASE=ACCELERATOR\n')
            return 0
        work = self.root / 'run'
        work.mkdir()
        with patch.object(runner, 'simulation_bambu', return_value=('bambu', {})), \
             patch('tools.ramulator.verify_install', return_value=(self.root / 'lib.so', {})), \
             patch('tools.execution.launch', side_effect=launch), \
             patch.dict(os.environ, RAMULATOR2_DIR=str(self.root)):
            row = runner.run_case(cases[4], a, profile, work, self.config)
        self.assertEqual(row['status'], 'PASS')
        self.assertEqual((row['dram_reads'], row['dram_writes'], row['core_cycles']), (0, 5, 12))
        self.assertIsNone(row['build_time_s'])
        self.assertIsNone(row['exec_time_s'])
        self.assertGreaterEqual(row['wall_time_s'], 0)
        self.assertEqual(ET.parse(work / 'input.xml').find('testbench').get('mode'), '3')

    def test_missing_ramulator_evidence_fails_even_with_successful_xml(self):
        a, cases, profile = runner.arguments(self.argv + ['--matrix', str(self.matrix), '--no-vcd'])
        initialized = 'Ramulator2 successfully initialized for interface 0\n'
        counters = '[MDPI-MEMORY] ID=0,CYCLES=12,DRAM_TICKS=9,READS=1,COMPLETED=1,WRITES=0,TIMEBASE=ACCELERATOR\n'
        for index, (text, expected) in enumerate((
                (initialized, 'Missing valid [MDPI-MEMORY] counters'),
                (counters, 'Missing Ramulator2 initialization evidence'),
                ('Sim: Driver terminated with code: 0\n', 'Missing Ramulator2 initialization evidence'),
                (initialized + '[MDPI-MEMORY] malformed\n', 'Missing valid [MDPI-MEMORY] counters'))):
            with self.subTest(log=text):
                work = self.root / ('evidence-' + str(index))
                work.mkdir()
                def launch(argv, work, log, env, timeout):
                    # Mimic Bambu honoring the explicit output directory.
                    output = next(flag.split('=', 1)[1] for flag in argv
                                  if flag.startswith('--output-directory='))
                    target = work / output
                    target.mkdir()
                    (target / 'bambu_results.xml').write_text(
                        '<results><timing><simulation return_value="0"><run>12</run></simulation></timing></results>')
                    log.write_text(text)
                    return 0
                with patch.object(runner, 'simulation_bambu', return_value=('bambu', {})), \
                     patch('tools.ramulator.verify_install', return_value=(self.root / 'lib.so', {})), \
                     patch('tools.execution.launch', side_effect=launch), \
                     patch.dict(os.environ, RAMULATOR2_DIR=str(self.root)):
                    row = runner.run_case(cases[1], a, profile, work, self.config)
                self.assertEqual(row['status'], 'FAIL')
                self.assertIn(expected, json.loads(row['extra_json'])['ramulator_evidence_errors'])

    def test_python38_syntax(self):
        for path in (Path(runner.__file__), Path(__file__)):
            ast.parse(path.read_text(), feature_version=(3, 8))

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

    def test_matrix_catalog_and_opaque_timing(self):
        entry, manifest = self.run_mock(['--matrix', str(self.matrix), '--no-vcd'])
        self.assertEqual(manifest['matrix_id'], 'calibration_matrix_v1')
        self.assertEqual(manifest['cases_total'], 8)
        self.assertEqual(json.loads((entry / 'matrix.json').read_text()), json.loads(self.matrix.read_text()))
        self.assertIsNone(manifest['timing']['build_time_s'])
        self.assertIsNone(manifest['timing']['exec_time_s'])
        with sqlite3.connect(str(self.root / 'store/catalog.sqlite')) as db:
            self.assertEqual(db.execute('select count(*) from sim_runs').fetchone()[0], 1)

    def test_all_targets_and_explicit_ddr_config(self):
        for board, memory in (('xcu55c', 'hbm'), ('xcu280', 'hbm'), ('xcu280', 'ddr'), ('xcu250', 'ddr')):
            args = list(self.argv)
            args[1], args[3] = board, memory
            a, cases, _ = runner.arguments(args + ['--matrix', str(self.matrix)])
            self.assertEqual((a.board, a.memory, len(cases)), (board, memory, 8))
        for board, memory in (('xcu55c', 'ddr'), ('xcu250', 'hbm')):
            with self.assertRaises(ValueError):
                runner.load_matrix(self.matrix, board, memory)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            runner.arguments(['--board', 'xcu280', '--memory', 'ddr', '--matrix', str(self.matrix)])




class InstalledCalibrationTests(unittest.TestCase):
    setUp = CalibrationTests.setUp

    def test_matrix_installed_simulation_without_hardware_receipt(self):
        import hashlib
        pin = json.loads((runner.ROOT / 'fpga/toolchain.json').read_text())
        prefix = self.root / 'bambu'
        (prefix / 'bin').mkdir(parents=True)
        binary = prefix / 'bin/bambu'
        binary.write_text('#!/bin/sh\necho "Version: 2026.11 Revision ' + pin['bambu']['revision'] + '"\n')
        binary.chmod(0o755)
        driver = prefix / 'share/panda/libmdpi/mdpi_driver.cpp'
        driver.parent.mkdir(parents=True)
        driver.write_text('#include "bambu/legacy_config.h"\n')
        ram = self.root / 'ramulator'
        for header in ('base/config.h', 'frontend/i_frontend.h', 'bambu/legacy_config.h'):
            path = ram / 'include/ramulator' / header
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        (ram / 'lib').mkdir()
        library = ram / 'lib/libramulator.so'
        library.write_bytes(b'offline-library')
        (ram / 'lib/libramulator.so.2').symlink_to(library.name)
        (ram / 'ramulator-receipt.json').write_text(json.dumps(dict(pin['ramulator2'],
            library_sha256=hashlib.sha256(library.read_bytes()).hexdigest(), build_evidence='offline fixture')))
        original = subprocess.run
        def process(command, **kwargs):
            if '00_check_env.sh' in str(command):
                return subprocess.CompletedProcess(command, 0, stdout='{"repo":{"commit":"offline"},"tools":{}}')
            return original(command, **kwargs)
        def launch(argv, work, log, env, timeout):
            self.assertEqual(argv[0], str(binary.resolve()))
            self.assertIn('--output-directory=output', argv)
            self.assertIn('-v5', argv)
            self.assertIn('--enable-ramulator', argv)
            self.assertEqual(env['RAMULATOR2_LIBDIR'], str(library.resolve().parent))
            self.assertEqual(env['LD_LIBRARY_PATH'].split(os.pathsep)[0], str(library.resolve().parent))
            self.assertEqual(Path(env['RAMULATOR2_CONFIG']).read_bytes(), self.config.read_bytes())
            (work / 'output').mkdir()
            (work / 'output/bambu_results.xml').write_text(
                '<results><timing><simulation return_value="0"><run>12</run></simulation></timing></results>')
            log.write_text('Ramulator2 successfully initialized for interface 0\n'
                           '[MDPI-MEMORY] DRAM_TICKS=9,READS=0,COMPLETED=0,WRITES=5\n')
            return 0
        environment = dict(os.environ, BAMBU_HLS=str(prefix), RAMULATOR2_DIR=str(ram))
        for key in ('FPGA_TOOLCHAIN_RECEIPT', 'FPGA_BAMBU_SOURCE', 'FPGA_RAMULATOR_RECEIPT', 'RAMULATOR2_LIBDIR'):
            environment.pop(key, None)
        with patch.dict(os.environ, environment, clear=True), \
             patch.object(runner.subprocess, 'run', side_effect=process), \
             patch('tools.execution.launch', side_effect=launch):
            for board, memory in (('xcu55c', 'hbm'), ('xcu280', 'hbm'),
                                  ('xcu280', 'ddr'), ('xcu250', 'ddr')):
                args = list(self.argv)
                args[1], args[3] = board, memory
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(runner.main(args + ['--matrix', str(self.matrix), '--no-vcd']), 0)
        for metrics in (self.root / 'store/sim_runs').glob('*/cases/*/metrics.json'):
            provenance = json.loads(json.loads(metrics.read_text())['extra_json'])['bambu']
            self.assertEqual(provenance['binary_sha256'], hashlib.sha256(binary.read_bytes()).hexdigest())
            self.assertIn('mdpi_sha256', provenance)
        binary.write_text('#!/bin/sh\necho "Revision deadbee"\n')
        with patch.dict(os.environ, environment, clear=True), self.assertRaises(ValueError):
            runner.simulation_bambu()


if __name__ == '__main__':
    unittest.main()
