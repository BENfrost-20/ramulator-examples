"""Offline HLS orchestration tests using a temporary mock repository."""
import ast
import csv
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
MOCK_SUITE = '''#!/usr/bin/env bash
set -euo pipefail
export MOCK_SUITE_NAME="$(basename "$(dirname "$0")")"
exec python3 - "$@" <<'PY'
import csv, json, os, sys
from pathlib import Path
import tools.execution
suite = os.environ['MOCK_SUITE_NAME']
scratch = Path(os.environ['RAMULATOR_BATCH'])
tools.execution.RESULTS.mkdir(exist_ok=True)
assert tools.execution.RESULTS == scratch
(scratch / (suite + '-arguments.json')).write_text(json.dumps(dict(argv=sys.argv[1:], J=os.environ['J'])))
if '--dry-run' in sys.argv:
    sys.exit(0)
run = scratch / ('run_' + suite)
(run / 'logs').mkdir(parents=True)
(run / 'cases').mkdir()
(run / 'work/obj_dir').mkdir(parents=True)
(run / 'work/obj_dir/huge.bin').write_text('must stay in scratch')
name = suite + '_case'
status = 'FAIL' if os.environ.get('MOCK_FAIL') == suite else 'PASS'
(run / 'logs' / (name + '.log')).write_text('mock execution')
(run / 'cases' / (name + '.json')).write_text(json.dumps(dict(test=name, status=status)))
(run / 'metadata.json').write_text(json.dumps(dict(suite=suite, cases={name: {'reason': 'mock'}})))
columns = 'board test_name status total_sim_cycles wall_time_s dram_read_reqs dram_write_reqs yaml_config log_file'.split()
with (run / 'summary.csv').open('w', newline='') as handle:
    writer = csv.writer(handle)
    writer.writerow(columns)
    writer.writerow(['xcu55c', name, status, 123, 0.25, 4, 0, '', 'logs/' + name + '.log'])
(run / '.complete').touch()
sys.exit(1 if status == 'FAIL' else 0)
PY
'''


class RunHLSTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / 'repo'
        scripts = self.repo / 'scripts'
        (scripts / 'hls_runtime').mkdir(parents=True)
        for name in ('02_run_hls.sh', 'run_hls.py', 'catalog.py', 'hls_runtime/sitecustomize.py'):
            shutil.copyfile(ROOT / 'scripts' / name, scripts / name)
        shutil.copyfile(ROOT / 'boards.json', self.repo / 'boards.json')
        self.provenance = dict(repo=dict(commit='mock-commit', dirty=False), tools={
            'bambu': dict(revision='mock-bambu', path='/mock/bambu', sha256='mock-sha'),
            'ramulator2': dict(revision='mock-ramulator', libraries=[dict(sha256='mock-lib-sha')]),
            'verilator': dict(version='mock-verilator')})
        check = scripts / '00_check_env.sh'
        check.write_text('#!/bin/bash\nif [[ "${MOCK_BAD_ENV:-}" == 1 ]]; then exit 2; fi\n'
                         'printf "%s\\n" \'' + json.dumps(self.provenance) + '\'\n')
        (self.repo / 'tools').mkdir()
        (self.repo / 'tools/__init__.py').write_text('')
        (self.repo / 'tools/execution.py').write_text(
            'from pathlib import Path\nRESULTS = Path(__file__).resolve().parents[1] / ".runs"\n')
        (self.repo / 'tools/golden.py').write_text('def compare(run, root):\n    (run / "compared").touch()\n    return 0\n')
        for suite in ('smoke', 'micro', 'openmp', 'gapbs', 'polybench', 'machsuite'):
            folder = self.repo / suite
            folder.mkdir()
            (folder / 'run.sh').write_text(MOCK_SUITE)
        self.ledger = self.repo / 'ledger'
        self.ledger.mkdir()
        (self.ledger / 'sim_runs.tsv').write_text('sentinel ledger\n')
        self.store = self.base / 'store'
        self.work = self.base / 'work'
        self.env = dict(os.environ, HOME=str(self.base), WORK_ROOT=str(self.work), THESIS_STORE=str(self.store))
        self.env.pop('J', None)

    def run_hls(self, *args, valid=True, defaults=True):
        command = ['/bin/bash', str(self.repo / 'scripts/02_run_hls.sh')]
        if defaults:
            command += ['--board', 'xcu55c', '--memory', 'hbm']
        result = subprocess.run([*command, *map(str, args)], env=self.env, text=True, capture_output=True)
        if valid:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def test_arguments(self):
        for args in ([], ['--board', 'xcu250'], ['--memory', 'hbm'],
                     ['--board', 'xcu55c', '--memory', 'ddr'],
                     ['--board', 'xcu280', '--memory', 'ddr'],
                     ['--board', 'xcu250', '--memory', 'hbm'],
                     ['--board', 'unknown', '--memory', 'hbm']):
            with self.subTest(args=args):
                self.run_hls(*args, defaults=False, valid=False)
        self.run_hls('--profile', 'custom', valid=False)
        self.run_hls('--jobs', '0', valid=False)
        self.assertFalse(self.store.exists())

    def test_dry_run_and_jobs_precedence(self):
        self.env['J'] = '3'
        self.run_hls('--dry-run', '--profile', 'quick', '--jobs', '5')
        self.assertFalse(self.store.exists())
        self.assertEqual((self.ledger / 'sim_runs.tsv').read_text(), 'sentinel ledger\n')
        scratch = next((self.work / 'verilator').iterdir())
        for suite in ('smoke', 'micro'):
            args = json.loads((scratch / (suite + '-arguments.json')).read_text())
            self.assertEqual(args['J'], '5')
            self.assertIn('--dry-run', args['argv'])
        self.assertFalse((self.repo / '.runs').exists())

    def test_end_to_end_and_failure_registration(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                self.env['MOCK_FAIL'] = 'micro' if fail else ''
                self.env['J'] = '6'
                self.run_hls('--profile', 'quick', '--tag', 'failed' if fail else 'passed',
                             '--notes', 'offline fixture', '--tests', '*case', valid=not fail)
                entry = next(path for path in (self.store / 'sim_runs').iterdir()
                             if path.name.endswith('failed' if fail else 'passed'))
                manifest = json.loads((entry / 'manifest.json').read_text())
                self.assertEqual(manifest['cases_total'], 2)
                self.assertEqual(manifest['cases_passed'], 1 if fail else 2)
                self.assertEqual(manifest['code_commit'], 'mock-commit')
                self.assertEqual(manifest['bambu_rev'], 'mock-bambu')
                self.assertEqual(manifest['ramulator_rev'], 'mock-ramulator')
                self.assertEqual(manifest['verilator_ver'], 'mock-verilator')
                self.assertFalse(manifest['has_vcd'])
                self.assertEqual(manifest['local_state'], 'full_local')
                self.assertEqual(manifest['timing']['jobs'], 6)
                self.assertEqual(set(manifest['timing']['phases_s']), {'smoke', 'micro'})
                self.assertGreater(manifest['timing']['exec_time_s'], 0)
                self.assertGreaterEqual(manifest['timing']['total_time_s'], manifest['timing']['exec_time_s'])
                self.assertEqual(json.loads((entry / 'env_check.json').read_text())['repo']['dirty'], False)
                with (entry / 'case_metrics.tsv').open() as handle:
                    metrics = list(csv.DictReader(handle, delimiter='\t'))
                self.assertEqual(len(metrics), 2)
                self.assertEqual(metrics[0]['wall_time_s'], '0.25')
                with (entry / 'summary.csv').open() as handle:
                    rows = list(csv.DictReader(handle))
                for row in rows:
                    self.assertTrue((entry / row['log_file']).is_file())
                self.assertEqual(len(list(entry.rglob('*_case.json'))), 2)
                self.assertFalse(list(entry.rglob('obj_dir')))
                self.assertFalse((self.repo / '.runs').exists())
                self.assertEqual((self.ledger / 'sim_runs.tsv').read_text(), 'sentinel ledger\n')
                with sqlite3.connect(self.store / 'catalog.sqlite') as db:
                    self.assertEqual(db.execute('SELECT cases_total FROM sim_runs WHERE sim_run_id=?',
                                                (entry.name,)).fetchone(), (2,))
                scratch = self.work / 'verilator' / entry.name
                args = json.loads((scratch / 'smoke-arguments.json').read_text())
                self.assertIn('--no-compare', args['argv'])
                self.assertIn('*case', args['argv'])

    def test_submodules_comparison_and_ledger_opt_in(self):
        result = self.run_hls('--profile', 'full', '--strict-submodules', valid=False)
        self.assertIn('uninitialized', result.stderr)
        result = self.run_hls('--profile', 'full', '--dry-run')
        self.assertIn('WARNING: skipping polybench', result.stderr)
        self.run_hls('--profile', 'custom', '--suites', 'smoke', '--tag', 'compare',
                     '--compare', '--update-ledger', '--skip-pin-check')
        entry = next((self.store / 'sim_runs').iterdir())
        scratch = self.work / 'verilator' / entry.name
        self.assertTrue((scratch / 'run_smoke/compared').exists())
        self.assertNotEqual((self.ledger / 'sim_runs.tsv').read_text(), 'sentinel ledger\n')
        self.assertEqual(json.loads((scratch / 'smoke-arguments.json').read_text())['J'], '8')

    def test_pin_failure_stops_before_suites(self):
        self.env['MOCK_BAD_ENV'] = '1'
        result = self.run_hls(valid=False)
        self.assertIn('Environment verification failed', result.stderr)
        self.assertFalse(self.store.exists())

    def test_python38_syntax(self):
        for path in ('catalog.py', 'run_hls.py', 'hls_runtime/sitecustomize.py'):
            ast.parse((ROOT / 'scripts' / path).read_text(), feature_version=(3, 8))


if __name__ == '__main__':
    unittest.main()
