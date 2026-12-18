"""Offline integration tests using the production catalog registration path."""
import argparse
import ast
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from analysis import accuracy, speedup, compare_traces
from analysis.store import ROOT, Store, output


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
                    w.writerow(['case_name', 'status', 'core_cycles', 'extra_json'])
                    w.writerow(['probe', 'PASS', cycles, json.dumps({'measurement': 'MDPI aggregate; ILA alignment unverified'})])
                    w.writerow(['zero', 'PASS', 0, '{}'])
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
        self.assertIn('ILA alignment unverified', row['notes'])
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

    def test_cli_reports(self):
        for module in ('accuracy', 'speedup'):
            out = Path(self.temp.name) / module
            subprocess.run([sys.executable, '-m', 'analysis.' + module, '--store', str(self.store), '--out', str(out)], check=True)
            for ext in ('tsv', 'csv', 'md', 'tex'):
                self.assertTrue((out / (module + '.' + ext)).exists())
            summary = json.loads((out / (module + '_summary.json')).read_text())
            self.assertIn('command', summary)
        self.assertIn('N/A', (out / 'speedup.md').read_text())
        self.assertIn(',,', (out / 'speedup.csv').read_text())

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
