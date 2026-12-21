"""Offline integration tests using the production catalog registration path."""
import argparse
import ast
import csv
import contextlib
import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from analysis import accuracy, speedup, compare_traces
from analysis.store import ROOT, Store, number, output, write_report


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name) / 'thesis-store'
        self.args = argparse.Namespace(hw_run=None, sim_run=None, vcs_run=None)
        for kind, field, identity, cycles, timing in [
                ('builds', 'build_id', 'build', None, {'total_time_s': 100}),
                ('hw_runs', 'hw_run_id', 'hw', 100, {'total_time_s': 5}),
                ('sim_runs', 'sim_run_id', 'sim', 110, {'total_time_s': 10, 'build_time_s': None, 'exec_time_s': 2}),
                ('vendor_sims', 'vendor_sim_id', 'vcs', 120, {'total_time_s': 30, 'exec_time_s': 8})]:
            entry = self.store / kind / identity
            entry.mkdir(parents=True)
            manifest = {field: identity, 'date_utc': '2026-01-01', 'board': 'test-board', 'memory': 'HBM',
                        'timing': timing, 'hw_ref_id': 'hw', 'build_id': 'build', 'notes': 'synthetic evidence'}
            (entry / 'manifest.json').write_text(json.dumps(manifest))
            if cycles is not None:
                with (entry / 'case_metrics.tsv').open('w', newline='') as handle:
                    w = csv.writer(handle, delimiter='\t')
                    w.writerow(['case_name', 'status', 'core_cycles', 'exec_time_s', 'extra_json'])
                    elapsed = {'hw_runs': 1, 'sim_runs': .5, 'vendor_sims': 4}[kind]
                    w.writerow(['probe', 'PASS', cycles, elapsed, json.dumps({'measurement': 'MDPI aggregate; ILA alignment unverified'})])
                    w.writerow(['zero', 'PASS', 0, 0, '{}'])
            subprocess.run([sys.executable, str(ROOT / 'scripts/catalog.py'), 'register', str(entry),
                            '--kind', kind, '--store', str(self.store), '--no-ledger'], check=True, capture_output=True)
        self.loaded = Store(self.store)

    def test_accuracy(self):
        rows, summary = accuracy.analyze(self.loaded, self.args)
        row = next(r for r in rows if r['case_name'] == 'probe')
        self.assertEqual(row['abs_err_sim_vs_hw'], 10)
        self.assertEqual(row['rel_err_sim_vs_hw_pct'], 10)
        self.assertEqual(summary['sim_vs_hw']['MAPE'], 10)
        self.assertEqual(summary['sim_vs_hw']['count'], 1)
        self.assertIn('ILA alignment unverified', row['hw_extra_json'])
        self.assertIsNone(next(r for r in rows if r['case_name'] == 'zero')['rel_err_sim_vs_hw_pct'])
        self.args.sim_run = 'missing'
        with self.assertRaises(ValueError):
            accuracy.analyze(self.loaded, self.args)

    def test_missing_and_speedup(self):
        rows, _ = speedup.analyze(self.loaded, self.args)
        self.assertEqual(rows[0]['vcs_over_ramulator_total'], 3)
        self.assertEqual(rows[0]['vcs_over_ramulator_exec'], 4)
        self.assertEqual(rows[0]['fpga_build_over_ramulator_total'], 10)
        self.assertIsNone(rows[0]['ramulator_build_time_s'])
        self.loaded.records['vendor_sims'].clear()
        rows, _ = accuracy.analyze(self.loaded, self.args)
        self.assertTrue(all(r['vcs_cycles'] is None for r in rows))

    def test_optional_hw_program_timing_round_trip(self):
        import sqlite3
        from analysis.store import timing
        entry = self.store / 'hw_runs/hw'
        path = entry / 'manifest.json'
        manifest = json.loads(path.read_text())
        rows, summary = speedup.analyze(self.loaded, self.args)
        self.assertIsNone(rows[0]['hw_program_time_s'])
        original_cases = summary['case_records']
        with sqlite3.connect(str(self.store / 'catalog.sqlite')) as db:
            self.assertIsNone(db.execute('select program_time_s from hw_runs').fetchone()[0])
        manifest['timing']['program_time_s'] = 3.7
        path.write_text(json.dumps(manifest))
        subprocess.run([sys.executable, str(ROOT / 'scripts/catalog.py'), 'register', str(entry),
                        '--kind', 'hw_runs', '--store', str(self.store), '--no-ledger'],
                       check=True, capture_output=True)
        loaded = Store(self.store)
        self.assertEqual(timing(loaded.records['hw_runs']['hw'])['program_time_s'], 3.7)
        with sqlite3.connect(str(self.store / 'catalog.sqlite')) as db:
            self.assertEqual(db.execute('select program_time_s from hw_runs').fetchone()[0], 3.7)
        rows, summary = speedup.analyze(loaded, self.args)
        self.assertEqual(rows[0]['hw_program_time_s'], 3.7)
        self.assertEqual(rows[0]['hw_total_time_s'], 5)
        self.assertEqual(summary['case_records'], original_cases)

    def test_cli_reports(self):
        for module in ('accuracy', 'speedup'):
            out = Path(self.temp.name) / module
            subprocess.run([sys.executable, '-m', 'analysis.' + module, '--store', str(self.store), '--out', str(out)], check=True)
            for ext in ('tsv', 'csv', 'md'):
                self.assertTrue((out / (module + '.' + ext)).exists())
            stems = ('speedup_cases', 'speedup_setup') if module == 'speedup' else ('accuracy_cycles', 'accuracy_traffic')
            for stem in stems:
                self.assertTrue((out / (stem + '.tex')).is_file())
            summary = json.loads((out / (module + '_summary.json')).read_text())
            self.assertIn('command', summary)
        self.assertIn('—', (out / 'speedup.md').read_text())
        self.assertIn(',,', (out / 'speedup.csv').read_text())

    def test_signed_bias_zero_reference_and_failed_cases(self):
        hw = self.loaded.records['hw_runs']['hw']
        sim = self.loaded.records['sim_runs']['sim']
        hw['cases']['probe']['core_cycles'] = 200
        sim['cases']['zero']['core_cycles'] = 40
        sim['cases']['failed'] = dict(status='PASS', functional_status='fail', core_cycles=999)
        hw['cases']['failed'] = dict(status='PASS', core_cycles=100)
        sim['cases']['exit'] = dict(status='PASS', exit_code=2, core_cycles=999)
        hw['cases']['exit'] = dict(status='PASS', core_cycles=100)
        sim['cases']['missing'] = dict(status='PASS', core_cycles=8)
        rows, summary = accuracy.analyze(self.loaded, self.args)
        probe = next(r for r in rows if r['case_name'] == 'probe')
        self.assertEqual(probe['signed_err_sim_vs_hw_pct'], -45)
        stats = summary['sim_vs_hw']
        self.assertEqual(stats['MAE'], 65)
        self.assertEqual(stats['MAPE'], 45)
        self.assertEqual(stats['mean_bias_pct'], -45)
        self.assertEqual(stats['coverage_mae'], '2/5')
        self.assertEqual(stats['coverage_pct'], '1/5')
        self.assertTrue(all(r['sim_cycles'] is None for r in rows if r['case_name'] in ('failed', 'exit')))
        self.assertTrue(summary['warnings'])

    def test_separate_traffic_and_numeric_parser(self):
        entry = self.store / 'vendor_sims/vcs/case_metrics.tsv'
        entry.write_text('case_name\tstatus\tcore_cycles\taxi_reads\taxi_writes\tdram_reads\textra_json\n'
                         'probe\tPASS\t120\t3\t4\t\t{}\n')
        loaded = Store(self.store)
        case = loaded.records['vendor_sims']['vcs']['cases']['probe']
        self.assertEqual(case['axi_reads'], '3')
        self.assertEqual(case['dram_reads'], '')
        rows, _ = accuracy.analyze(loaded, self.args)
        row = next(r for r in rows if r['case_name'] == 'probe')
        self.assertEqual(row['vcs_axi_reads'], 3)
        self.assertIsNone(row['vcs_dram_reads'])
        for value in (True, False, 'nan', 'inf', -1):
            self.assertIsNone(number(value))

    def test_validation_warnings_and_explicit_mismatches(self):
        sim = self.loaded.records['sim_runs']['sim']
        sim['manifest']['hw_ref_id'] = None
        sim['hw_ref_id'] = None
        self.args.hw_run, self.args.sim_run, self.args.vcs_run = 'hw', 'sim', 'vcs'
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            _, summary = accuracy.analyze(self.loaded, self.args)
        self.assertIn('hw_ref_id is null', stderr.getvalue())
        self.assertTrue(any('hw_ref_id is null' in w for w in summary['warnings']))
        hw = self.loaded.records['hw_runs']['hw']
        for field in ('parameters', 'clock', 'memory'):
            original = copy.deepcopy(self.loaded)
            if field == 'parameters':
                hw['cases']['probe']['parameters'] = {'words': 128}
                sim['cases']['probe']['parameters'] = {'words': 256}
            elif field == 'clock':
                hw['manifest']['clock_ns'] = 10
                sim['manifest']['period_ns'] = 5
            else:
                sim['manifest']['memory'] = 'DDR'
            with self.assertRaisesRegex(ValueError, 'Explicit mismatch'):
                accuracy.analyze(self.loaded, self.args)
            self.args.allow_mismatch = True
            rows, summary = speedup.analyze(self.loaded, self.args)
            self.assertEqual(rows[0]['validation_status'], 'mismatch allowed')
            self.assertTrue(any('Explicit mismatch' in w for w in summary['warnings']))
            self.args.allow_mismatch = False
            self.loaded = original
            hw = self.loaded.records['hw_runs']['hw']
            sim = self.loaded.records['sim_runs']['sim']

    def test_promoted_timing_and_opt_in_fallback(self):
        manifest = self.loaded.records['builds']['build']['manifest']
        manifest.update(promoted_from_scratch='/external/scratch',
                        timing=dict(total_time_s=406.5, hls_time_s=0, impl_time_s=0,
                                    phases_s={'report_check_s': 403}),
                        wall_seconds=dict(generate=1, prepare=2, package=3, link=100))
        rows, _ = speedup.analyze(self.loaded, self.args)
        self.assertIsNone(rows[0]['fpga_build_total_time_s'])
        self.assertIsNone(rows[0]['fpga_plus_hw_over_ramulator_total'])
        self.args.use_wall_seconds_fallback = True
        rows, summary = speedup.analyze(self.loaded, self.args)
        self.assertEqual(rows[0]['fpga_build_total_time_s'], 106)
        self.assertEqual(rows[0]['fpga_timing_source'], 'wall_seconds')
        self.assertTrue(summary['wall_seconds_fallback'])
        manifest.update(promotion_timing={'total_time_s': 4}, timing={'total_time_s': 120})
        rows, summary = speedup.analyze(self.loaded, self.args)
        self.assertEqual(rows[0]['fpga_build_total_time_s'], 120)
        self.assertFalse(summary['wall_seconds_fallback'])

    def test_multi_target_and_imported_reports(self):
        for kind, field, original in [('hw_runs', 'hw_run_id', 'hw'),
                                      ('sim_runs', 'sim_run_id', 'sim'),
                                      ('vendor_sims', 'vendor_sim_id', 'vcs')]:
            row = copy.deepcopy(self.loaded.records[kind][original])
            row[field] += '-ddr'
            row.update(board='other-board', memory='DDR')
            row['manifest'].update(board='other-board', memory='DDR', hw_ref_id='hw-ddr')
            self.loaded.records[kind][row[field]] = row
        self.args.hw_run = ['hw', 'hw-ddr']
        self.args.sim_run = ['sim', 'sim-ddr']
        self.args.vcs_run = ['vcs', 'vcs-ddr']
        rows, summary = accuracy.analyze(self.loaded, self.args)
        self.assertEqual(len(summary['comparisons']), 2)
        out = Path(self.temp.name) / 'multi'
        out.mkdir()
        write_report(out, 'accuracy', rows, summary)
        merged = Path(self.temp.name) / 'merged'
        subprocess.run([sys.executable, '-m', 'analysis.accuracy', '--reports', str(out),
                        str(out / 'accuracy_summary.json'), '--out', str(merged)], check=True)
        report = json.loads((merged / 'accuracy_summary.json').read_text())
        self.assertEqual(report['rows'], len(rows))
        self.assertEqual(len(report['comparisons']), 2)
        speed_rows, speed_summary = speedup.analyze(self.loaded, self.args)
        self.assertEqual(len(speed_rows), 2)
        write_report(out, 'speedup', speed_rows, speed_summary)
        subprocess.run([sys.executable, '-m', 'analysis.speedup', '--reports', str(out), '--out', str(merged)], check=True)
        imported = json.loads((merged / 'speedup_summary.json').read_text())
        self.assertEqual(imported['rows'], 2)
        self.assertEqual(imported['case_records'], speed_summary['case_records'])
        for stem in ('speedup_cases', 'accuracy_cycles', 'accuracy_traffic'):
            tex = (out / (stem + '.tex')).read_text()
            self.assertIn('Target', tex)
            self.assertIn(r'\addlinespace', tex)
            self.assertEqual(tex.count('test-board/HBM'), 1)

    def test_compact_tables_full_precision_and_artifacts(self):
        for module in (accuracy, speedup):
            rows, summary = module.analyze(self.loaded, self.args)
            name = summary['report']
            out = Path(self.temp.name) / name
            out.mkdir()
            extra = out / 'details.txt'
            extra.write_text('additional artifact')
            write_report(out, name, rows, summary, [extra])
            data = json.loads((out / (name + '_summary.json')).read_text())
            self.assertEqual(set(data['artifacts']), {str(p.resolve()) for p in out.iterdir()})
            self.assertEqual(data['records'], rows)
            tex_files = sorted(out.glob('*.tex'))
            self.assertEqual(len(tex_files), 2)
            tex = '\n'.join(path.read_text() for path in tex_files)
            md = (out / (name + '.md')).read_text()
            self.assertIn('\\toprule', tex)
            self.assertIn('\\midrule', tex)
            self.assertIn('\\bottomrule', tex)
            self.assertIn('\\cmidrule(lr)', tex)
            self.assertNotIn('}{l}{', tex)
            self.assertNotIn('\\resizebox', tex)
            self.assertIn('r}', tex)
            for content in (md, tex):
                for forbidden in ('extra_json', 'provenance', str(self.store), 'synthetic evidence', '{"'):
                    self.assertNotIn(forbidden, content)
            self.assertFalse(list(out.glob('*.png')) + list(out.glob('*.pdf')))
            self.assertEqual(tex.count('\\begin{tabular}'), 2)
            if name == 'accuracy':
                self.assertIn('Coverage', md)
                self.assertIn('Traffic counters', md)
            else:
                self.assertIn('Per-case execution', md)
                self.assertIn('One-time setup', md)

    def test_per_case_speedups_and_common_total(self):
        for kind, identity, elapsed in [('hw_runs', 'hw', .5), ('sim_runs', 'sim', .25), ('vendor_sims', 'vcs', 3)]:
            self.loaded.records[kind][identity]['cases']['zero']['exec_time_s'] = elapsed
        rows, summary = speedup.analyze(self.loaded, self.args)
        cases = summary['case_records']
        probe = next(r for r in cases if r['case_name'] == 'probe')
        self.assertEqual(probe['ram_exec_time_s'], .5)
        self.assertEqual(probe['vcs_exec_time_s'], 4)
        self.assertEqual(probe['hw_exec_time_s'], 1)
        self.assertEqual(probe['vcs_over_ram_exec'], 8)
        self.assertEqual(probe['hw_over_ram_exec'], 2)
        self.assertEqual(probe['vcs_over_hw_exec'], 4)
        total = next(r for r in cases if r['row_kind'] == 'total')
        self.assertEqual(total['ram_exec_time_s'], .75)
        self.assertEqual(total['vcs_exec_time_s'], 7)
        self.assertAlmostEqual(total['vcs_over_ram_exec'], 7 / .75)
        self.assertAlmostEqual(total['hw_over_ram_exec'], 1.5 / .75)
        self.assertAlmostEqual(total['vcs_over_hw_exec'], 7 / 1.5)
        self.assertEqual(rows[0]['vcs_exec_time_s'], 8)  # Run total remains independent.
        self.loaded.records['hw_runs']['hw']['cases']['zero']['exec_time_s'] = None
        for source in ('hw_runs', 'sim_runs', 'vendor_sims'):
            self.loaded.records[source][{'hw_runs': 'hw', 'sim_runs': 'sim', 'vendor_sims': 'vcs'}[source]]['cases']['bad'] = dict(
                status='FAIL' if source == 'sim_runs' else 'PASS', exec_time_s=999)
        _, summary = speedup.analyze(self.loaded, self.args)
        total = next(r for r in summary['case_records'] if r['row_kind'] == 'total')
        self.assertEqual(total['common_cases'], 1)
        self.assertEqual(total['total_cases'], 3)
        self.assertEqual(total['vcs_exec_time_s'], 4)
        self.assertEqual(total['ram_exec_time_s'], .5)
        self.assertEqual(total['hw_exec_time_s'], 1)
        self.assertEqual(total['vcs_over_ram_exec'], 8)
        bad = next(r for r in summary['case_records'] if r['case_name'] == 'bad')
        self.assertIsNone(bad['vcs_over_ram_exec'])
        self.assertEqual(bad['vcs_over_hw_exec'], 1)
        self.assertEqual(bad['ram_status'], 'excluded')

    def test_case_missing_times_and_zero_denominators(self):
        _, summary = speedup.analyze(self.loaded, self.args)
        zero = next(r for r in summary['case_records'] if r['case_name'] == 'zero')
        self.assertEqual(zero['ram_exec_time_s'], 0)
        self.assertIsNone(zero['vcs_over_ram_exec'])
        self.assertEqual(zero['vcs_over_hw_exec_exclusion'], 'zero denominator')
        for items in self.loaded.records.values():
            for record in items.values():
                for case in record['cases'].values():
                    case.pop('exec_time_s', None)
        _, summary = speedup.analyze(self.loaded, self.args)
        total = next(r for r in summary['case_records'] if r['row_kind'] == 'total')
        self.assertIsNone(total['ram_exec_time_s'])
        self.assertEqual(total['common_cases'], 0)
        self.assertEqual(total['ram_exclusion'], 'no common valid cases')

    def test_case_metrics_timing_loader_precision_and_editorial_format(self):
        for kind, identity, elapsed in [('hw_runs', 'hw', 2.5), ('sim_runs', 'sim', .03523464599857107),
                                        ('vendor_sims', 'vcs', 2116.3931159090134)]:
            (self.store / kind / identity / 'case_metrics.tsv').write_text(
                'case_name\tstatus\tcore_cycles\texec_time_s\n'
                'memory_benchmark_word_write\tPASS\t100\t' + str(elapsed) + '\n')
        rows, summary = speedup.analyze(Store(self.store), self.args)
        out = Path(self.temp.name) / 'case-format'
        out.mkdir()
        write_report(out, 'speedup', rows, summary)
        raw = (out / 'speedup_cases.csv').read_text()
        self.assertIn('memory_benchmark_word_write', raw)
        self.assertIn('0.03523464599857107', raw)
        tex = (out / 'speedup_cases.tex').read_text()
        md = (out / 'speedup.md').read_text()
        self.assertNotIn('memory_benchmark_', tex)
        self.assertIn(r'word\_write', tex)
        self.assertIn('0.035', tex)
        self.assertIn('2,116.39', tex)
        self.assertIn(r'$\times$', tex)
        self.assertIn('x |', md)
        self.assertNotIn('Target', tex)
        self.assertIn('Exec time (s)', tex)
        self.assertNotIn('}{l}{', tex)
        self.assertTrue(tex.startswith(r'\begin{tabular}'))
        self.assertTrue(tex.rstrip().endswith(r'\end{tabular}'))
        self.assertIn('Total', tex)
        self.assertEqual(tex.count(r'\begin{tabular}'), 1)

    def test_shortening_requires_shared_prefix(self):
        from analysis.reporting import case_labels
        labels = case_labels([{'case_name': 'memory_benchmark_repeat'}, {'case_name': 'probe'}])
        self.assertEqual(labels('memory_benchmark_repeat'), 'memory_benchmark_repeat')
        labels = case_labels([{'case_name': 'memory_benchmark_repeat'}, {'case_name': 'Total', 'row_kind': 'total'}])
        self.assertEqual(labels('memory_benchmark_repeat'), 'repeat')

    def test_direct_and_module_cli(self):
        for name in ('speedup', 'accuracy'):
            records = []
            for mode in ('direct', 'module'):
                out = Path(self.temp.name) / (name + '-' + mode)
                entry = [str(ROOT / 'analysis' / (name + '.py'))] if mode == 'direct' else ['-m', 'analysis.' + name]
                result = subprocess.run([sys.executable, '-B'] + entry + ['--store', str(self.store), '--out', str(out)],
                                        cwd=str(ROOT), text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads((out / (name + '_summary.json')).read_text())
                records.append(report['records'])
                if name == 'speedup':
                    self.assertTrue((out / 'speedup_cases.tsv').is_file())
                    self.assertEqual(len(report['case_records']), 3)
            self.assertEqual(records[0], records[1])

    def test_missing_metadata_is_not_an_explicit_mismatch(self):
        hw = self.loaded.records['hw_runs']['hw']
        sim = self.loaded.records['sim_runs']['sim']
        hw['cases']['probe']['parameters'] = {'words': None}
        sim['cases']['probe']['parameters'] = {'words': 128}
        hw['manifest']['clock_ns'] = 10
        sim['manifest']['period_ns'] = '10.0'
        rows, _ = accuracy.analyze(self.loaded, self.args)
        self.assertEqual(next(r for r in rows if r['case_name'] == 'probe')['hw_cycles'], 100)
        sim['cases']['probe']['period_ns'] = 5
        with self.assertRaisesRegex(ValueError, 'clock'):
            accuracy.analyze(self.loaded, self.args)

    def test_run_failure_and_declared_missing_case_coverage(self):
        sim = self.loaded.records['sim_runs']['sim']
        hw = self.loaded.records['hw_runs']['hw']
        sim['manifest']['exit_code'] = 1
        hw['manifest']['selected_cases'] = ['probe', 'zero', 'never-recorded']
        rows, summary = accuracy.analyze(self.loaded, self.args)
        self.assertEqual(summary['sim_vs_hw']['coverage_mae'], '0/3')
        self.assertTrue(all(r['sim_cycles'] is None for r in rows))
        row = next(r for r in rows if r['case_name'] == 'never-recorded')
        self.assertEqual(row['hw_status'], 'excluded')
        self.assertIsNone(row['hw_cycles'])
        speed_rows, _ = speedup.analyze(self.loaded, self.args)
        self.assertIsNone(speed_rows[0]['ramulator_exec_time_s'])

    def test_top_level_timing_precedence(self):
        manifest = self.loaded.records['sim_runs']['sim']['manifest']
        manifest['total_time_s'] = 12.3456789012345
        rows, summary = speedup.analyze(self.loaded, self.args)
        self.assertEqual(rows[0]['ramulator_total_time_s'], 12.3456789012345)
        out = Path(self.temp.name) / 'precision'
        out.mkdir()
        write_report(out, 'speedup', rows, summary)
        self.assertIn('12.3456789012345', (out / 'speedup.csv').read_text())
        self.assertNotIn('12.3456789012345', (out / 'speedup.md').read_text())

    def test_trace(self):
        path = Path(self.temp.name) / 'trace.jsonl'
        path.write_text('\n'.join(json.dumps(dict(event=e, cycles_from_start=c, case='probe')) for e, c in [('AR', 2), ('R', 7), ('AW', 9), ('W', 10), ('B', 14)]))
        trace = compare_traces.load(path)
        row = compare_traces.compare(trace, trace)[0]
        self.assertEqual(row['ar_to_r']['ref'], 5)
        self.assertEqual(row['aw_w_to_b']['ref'], 4)
        self.assertIsNone(row['core_cycles']['delta'])
        summary = Path(self.temp.name) / 'summary.json'
        summary.write_text(json.dumps({'core_cycles': 20, 'drain_cycles': 21}))
        self.assertEqual(next(iter(compare_traces.load(summary).values()))['core_cycles'], 20)
        out = Path(self.temp.name) / 'trace-report'
        subprocess.run([sys.executable, '-m', 'analysis.compare_traces', '--ref-file', str(path), '--cand-file', str(path), '--out', str(out)], check=True)
        self.assertTrue((out / 'trace_diff.md').exists())
        (path.parent / 'results.jsonl').write_text(json.dumps({'case': 'probe', 'core_cycles': 20, 'drain_cycles': 21}) + '\n')
        subprocess.run([sys.executable, '-m', 'analysis.compare_traces', '--ref-file', str(path), '--cand-file', str(path), '--out', str(out)], check=True)
        report = json.loads((out / 'trace_diff.json').read_text())
        self.assertEqual(report['rows'][0]['core_cycles']['delta'], 0)

    def test_python38_syntax(self):
        for path in (ROOT / 'analysis').rglob('*.py'):
            ast.parse(path.read_text(), feature_version=(3, 8))

    def test_output_guard(self):
        args = argparse.Namespace(out=ROOT / 'analysis' / 'rejected-report', store=self.store, allow_in_repo=False)
        with self.assertRaises(ValueError):
            output(args)
        result = subprocess.run([sys.executable, '-m', 'analysis.accuracy', '--store', str(self.store),
                                 '--out', str(args.out)], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--allow-in-repo', result.stderr)
