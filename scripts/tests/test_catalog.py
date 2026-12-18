"""Offline CLI contract tests; every store and ledger is temporary."""

import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'catalog.py'
SPEC = importlib.util.spec_from_file_location('catalog', SCRIPT)
CATALOG = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CATALOG)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = self.root / 'store'
        self.ledger = self.root / 'ledger'
        self.env = dict(os.environ, HOME=str(self.root), THESIS_STORE=str(self.store))

    def cli(self, *args, success=True):
        result = subprocess.run([sys.executable, '-B', str(SCRIPT), '--store', str(self.store),
                                 '--ledger-dir', str(self.ledger), *map(str, args)],
                                env=self.env, text=True, capture_output=True)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('ERROR:', result.stderr)
        return result

    def query(self, sql):
        with sqlite3.connect(self.store / 'catalog.sqlite') as db:
            return db.execute(sql).fetchall()

    def entry(self, kind, name='entry-1', date='2026-12-18T10:00:00Z'):
        entry = self.store / kind / name
        entry.mkdir(parents=True, exist_ok=True)
        manifest = {CATALOG.TABLES[kind][0]: name, 'date_utc': date,
                    'board': 'test-board', 'memory': 'test-memory', 'notes': 'offline fixture'}
        (entry / 'manifest.json').write_text(json.dumps(manifest))
        return entry

    def rows(self, path):
        with path.open(newline='') as handle:
            return list(csv.DictReader(handle, delimiter='\t'))

    def test_init_schema_layout_headers_and_idempotence(self):
        self.cli('init')
        for kind, columns in CATALOG.TABLES.items():
            self.assertTrue((self.store / kind).is_dir())
            self.assertEqual([row[1] for row in self.query(f'PRAGMA table_info({kind})')], columns)
            ledger_columns = CATALOG.LEDGER_COLUMNS[kind]
            self.assertEqual((self.ledger / f'{kind}.tsv').read_text(), '\t'.join(ledger_columns) + '\n')
            tracked_header = SCRIPT.parents[1] / 'ledger' / f'{kind}.tsv'
            self.assertEqual(tracked_header.read_text().splitlines()[:1], ['\t'.join(ledger_columns)])
        for table, fields in [('artifacts', CATALOG.ARTIFACTS), ('case_metrics', CATALOG.METRICS)]:
            info = self.query(f'PRAGMA table_info({table})')
            self.assertEqual([row[1] for row in info], ['entry_kind', 'entry_id', *fields])
            self.assertEqual([row[1] for row in info if row[5]], ['entry_kind', 'entry_id', fields[0]])
        self.cli('init')

    def test_register_all_kinds_roles_hashes_and_deterministic_ledgers(self):
        files = {'kernel.xclbin': 'bitstream', 'kernel.xo': 'bitstream',
                 'wave.vcd': 'waveform', 'wave.vcd.zst': 'waveform', 'wave.fst': 'waveform',
                 'stats.tsv': 'metrics', 'stats.csv': 'metrics', 'build.log': 'log',
                 'run': 'executable', 'nested/input.dat': 'other', 'manifest.json': 'manifest'}
        for kind in CATALOG.TABLES:
            with self.subTest(kind=kind):
                entry = self.entry(kind)
                for name in files:
                    path = entry / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if name != 'manifest.json':
                        path.write_bytes(b'offline artifact\n')
                (entry / 'run').chmod(0o755)
                self.cli('register', entry, '--kind', kind)
                artifacts = self.rows(entry / 'artifacts.tsv')
                self.assertEqual(len(artifacts), len(files))
                self.assertEqual([r['rel_path'] for r in artifacts], sorted(files))
                for row in artifacts:
                    path = entry / row['rel_path']
                    self.assertEqual(row['role'], files[row['rel_path']])
                    self.assertEqual(row['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
                    self.assertEqual(int(row['size_bytes']), path.stat().st_size)
                    self.assertEqual(row['present_local'], '1')
                self.assertEqual(self.query(f'SELECT artifacts_count,local_state,store_rel_path FROM {kind}'),
                                 [(len(files), 'local', f'{kind}/entry-1')])
                before = (self.ledger / f'{kind}.tsv').read_bytes()
                self.cli('register', entry, '--kind', kind)
                self.assertEqual((self.ledger / f'{kind}.tsv').read_bytes(), before)
                # Insert in reverse order to prove date/ID sorting, not insertion order.
                older = self.entry(kind, 'z', '2026-12-17T00:00:00Z')
                same_date = self.entry(kind, 'a')
                for other in (older, same_date):
                    self.cli('register', other, '--kind', kind)
                rows = self.rows(self.ledger / f'{kind}.tsv')
                self.assertEqual([r[CATALOG.TABLES[kind][0]] for r in rows], ['z', 'a', 'entry-1'])

    def test_metrics_tsv_and_summary_csv_upsert(self):
        entry = self.entry('sim_runs')
        (entry / 'case_metrics.tsv').write_text(
            'case_name\tstatus\tcore_cycles\tdrain_cycles\tdram_reads\tdram_writes\tmape\textra_json\twall_time_s\tbuild_time_s\texec_time_s\n'
            'case1\tPASS\t10\t2\t3\t4\t0.5\t{"source":"fixture"}\t4.5\t3.0\t1.5\n')
        self.cli('register', entry, '--kind', 'sim_runs')
        row = self.query('SELECT * FROM case_metrics')[0]
        self.assertEqual(row[:10], ('sim_runs', 'entry-1', 'case1', 'PASS', 10, 2, 3, 4, 0.5,
                                    '{"source":"fixture"}'))
        self.assertEqual(row[10:], (4.5, 3.0, 1.5))
        (entry / 'case_metrics.tsv').unlink()
        (entry / 'summary.csv').write_text(
            'board,test_name,status,total_sim_cycles,wall_time_s,dram_read_reqs,dram_write_reqs,yaml_config,log_file\n'
            'test-board,case2,PASS,20,1.2,5,6,config.yaml,logs/case2.log\n'
            'test-board,failed,ERROR,,0.1,,,config.yaml,logs/failed.log\n')
        self.cli('register', entry, '--kind', 'sim_runs')
        rows = self.query('SELECT case_name,core_cycles,dram_reads,dram_writes,extra_json FROM case_metrics ORDER BY case_name')
        self.assertEqual(rows[0][:4], ('case2', 20, 5, 6))
        self.assertNotIn('wall_time_s', json.loads(rows[0][4]))
        self.assertEqual(json.loads(rows[0][4])['log_file'], 'logs/case2.log')
        self.assertEqual(self.query('SELECT wall_time_s,build_time_s,exec_time_s FROM case_metrics ORDER BY case_name'),
                         [(1.2, None, None), (0.1, None, None)])
        self.assertEqual(rows[1][:4], ('failed', None, None, None))

    def test_manifest_timing_forms_all_kinds_and_deterministic_export(self):
        expected_fields = {
            'builds': {'total_time_s': 10.5, 'hls_time_s': 2.5, 'impl_time_s': 8.0, 'jobs': 4},
            'hw_runs': {'total_time_s': 3.5, 'exec_time_s': 2.5},
            'sim_runs': {'total_time_s': 8.5, 'build_time_s': 6.0, 'exec_time_s': 2.5, 'jobs': 2},
            'vendor_sims': {'total_time_s': 9.5, 'build_time_s': 7.0, 'exec_time_s': 2.5, 'jobs': 3},
        }
        for kind, fields in expected_fields.items():
            for nested in (False, True):
                with self.subTest(kind=kind, nested=nested):
                    entry = self.entry(kind, 'nested' if nested else 'flat')
                    manifest = json.loads((entry / 'manifest.json').read_text())
                    timing = dict(fields, phases_s={'setup': 0.5, 'execution': 2.0})
                    manifest.update({'timing': timing} if nested else timing)
                    (entry / 'manifest.json').write_text(json.dumps(manifest))
                    self.cli('register', entry, '--kind', kind)
                    columns = [*fields, 'timing_phases_json']
                    row = self.query(f'SELECT {", ".join(columns)} FROM {kind} '
                                     f"WHERE {CATALOG.TABLES[kind][0]}='{entry.name}'")[0]
                    self.assertEqual(row[:-1], tuple(fields.values()))
                    self.assertEqual(row[-1], '{"execution":2.0,"setup":0.5}')
                    types = dict((item[1], item[2]) for item in self.query(f'PRAGMA table_info({kind})'))
                    for field in fields:
                        self.assertEqual(types[field], 'INTEGER' if field == 'jobs' else 'REAL')
                    self.assertEqual(types['timing_phases_json'], 'TEXT')
                    ledger_rows = self.rows(self.ledger / f'{kind}.tsv')
                    ledger_row = next(r for r in ledger_rows if r[CATALOG.TABLES[kind][0]] == entry.name)
                    self.assertNotIn('timing_phases_json', ledger_row)
                    for field, value in fields.items():
                        self.assertEqual(float(ledger_row[field]), value)
            before = (self.ledger / f'{kind}.tsv').read_bytes()
            self.cli('sync')
            self.assertEqual((self.ledger / f'{kind}.tsv').read_bytes(), before)
            self.assertEqual([r[CATALOG.TABLES[kind][0]] for r in self.rows(self.ledger / f'{kind}.tsv')],
                             ['flat', 'nested'])

    def test_top_level_timing_precedence_and_missing_values(self):
        entry = self.entry('sim_runs')
        manifest = json.loads((entry / 'manifest.json').read_text())
        manifest.update(total_time_s=7.5, exec_time_s=None, jobs=3,
                        timing={'total_time_s': 99, 'exec_time_s': 1.5, 'jobs': 8})
        (entry / 'manifest.json').write_text(json.dumps(manifest))
        self.cli('register', entry, '--kind', 'sim_runs')
        self.assertEqual(self.query('SELECT total_time_s,build_time_s,exec_time_s,jobs,timing_phases_json FROM sim_runs'),
                         [(7.5, None, None, 3, None)])
        row = self.rows(self.ledger / 'sim_runs.tsv')[0]
        self.assertEqual(row['build_time_s'], '')
        self.assertEqual(row['exec_time_s'], '')

    def test_sync_rebuilds_empty_and_legacy_databases(self):
        self.store.mkdir()
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                database = self.store / 'catalog.sqlite'
                if database.exists():
                    database.unlink()
                database.touch()
                if legacy:
                    with sqlite3.connect(database) as db:
                        for kind in CATALOG.TABLES:
                            db.execute(f'CREATE TABLE {kind} (old_column TEXT)')
                        db.execute('CREATE TABLE case_metrics (old_column TEXT)')
                self.cli('sync')
                for kind, columns in CATALOG.TABLES.items():
                    self.assertEqual([r[1] for r in self.query(f'PRAGMA table_info({kind})')], columns)
                types = {r[1]: r[2] for r in self.query('PRAGMA table_info(case_metrics)')}
                for field in ('wall_time_s', 'build_time_s', 'exec_time_s'):
                    self.assertEqual(types[field], 'REAL')
                entry = self.entry('sim_runs')
                self.cli('register', entry, '--kind', 'sim_runs')
                self.assertEqual(self.query('SELECT COUNT(*) FROM sim_runs'), [(1,)])

    def test_sync_rebuild_remote_rows_and_stale_records(self):
        for kind in CATALOG.TABLES:
            entry = self.entry(kind)
            self.cli('register', entry, '--kind', kind)
            with (entry / 'artifacts.tsv').open('a') as handle:
                handle.write('remote/wave.vcd.zst\twaveform\t42\t' + 'a' * 64 + '\t0\n')
        before = {kind: (self.ledger / f'{kind}.tsv').read_bytes() for kind in CATALOG.TABLES}
        (self.store / 'catalog.sqlite').unlink()
        self.cli('sync')
        self.assertEqual(self.query('SELECT COUNT(*) FROM artifacts'), [(8,)])
        self.assertEqual(self.query('SELECT COUNT(*) FROM artifacts WHERE present_local=0 AND size_bytes=42'), [(4,)])
        after = {kind: (self.ledger / f'{kind}.tsv').read_bytes() for kind in CATALOG.TABLES}
        self.assertNotEqual(before, after)
        self.cli('sync')
        self.assertEqual(after, {kind: (self.ledger / f'{kind}.tsv').read_bytes() for kind in CATALOG.TABLES})
        for kind in CATALOG.TABLES:
            rows = self.rows(self.store / kind / 'entry-1/artifacts.tsv')
            remote = next(r for r in rows if r['present_local'] == '0')
            self.assertEqual(remote['sha256'], 'a' * 64)
            self.assertEqual(self.query(f'SELECT local_state FROM {kind}'), [('partial',)])
        (self.store / 'builds/entry-1/manifest.json').unlink()
        self.cli('sync')
        self.assertEqual(self.query('SELECT COUNT(*) FROM builds'), [(0,)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM artifacts WHERE entry_kind='builds'"), [(0,)])

    def test_verify_intact_tampered_missing_and_remote(self):
        entry = self.entry('hw_runs')
        data = entry / 'output.log'
        data.write_text('original')
        self.cli('register', entry, '--kind', 'hw_runs')
        self.cli('verify', entry)
        data.write_text('tampered')
        self.assertIn('SHA256 mismatch', self.cli('verify', entry, success=False).stderr)
        data.unlink()
        self.assertIn('Missing artifact', self.cli('verify', entry, success=False).stderr)
        self.cli('sync', '--refresh-artifacts')
        self.cli('verify', entry)
        row = next(r for r in self.rows(entry / 'artifacts.tsv') if r['rel_path'] == 'output.log')
        self.assertEqual(row['present_local'], '0')
        self.assertEqual(row['sha256'], hashlib.sha256(b'original').hexdigest())

    def test_list_and_read_only_queries(self):
        entry = self.entry('builds')
        self.cli('register', entry, '--kind', 'builds')
        self.assertIn('entry-1', self.cli('list', '--kind', 'builds').stdout)
        self.assertEqual(self.cli('query', '--sql', 'SELECT build_id FROM builds').stdout, 'build_id\nentry-1\n')
        self.assertEqual(self.cli('query', '--sql', 'WITH c AS (SELECT * FROM builds) SELECT count(*) AS n FROM c').stdout,
                         'n\n1\n')
        for sql in ('DELETE FROM builds', 'DROP TABLE builds', 'PRAGMA user_version=9',
                    'WITH c AS (SELECT 1) DELETE FROM builds', 'SELECT 1; DELETE FROM builds'):
            with self.subTest(sql=sql):
                self.cli('query', '--sql', sql, success=False)
        self.assertEqual(self.query('SELECT COUNT(*) FROM builds'), [(1,)])

    def test_invalid_manifests_and_paths_do_not_register(self):
        entry = self.entry('builds')
        for manifest in ([], {}, {'build_id': 'wrong', 'date_utc': '2026-12-18'},
                         {'build_id': 'entry-1'}, {'build_id': 'entry-1', 'date_utc': 42}):
            with self.subTest(manifest=manifest):
                (entry / 'manifest.json').write_text(json.dumps(manifest))
                self.cli('register', entry, '--kind', 'builds', success=False)
        self.entry('builds')
        self.cli('register', entry, '--kind', 'sim_runs', success=False)
        (entry / 'artifacts.tsv').write_text('rel_path\trole\tsize_bytes\tsha256\tpresent_local\n../escape\tother\t1\tx\t0\n')
        self.assertIn('Unsafe artifact path', self.cli('register', entry, '--kind', 'builds', success=False).stderr)

    def test_environment_default_and_location_options_after_subcommand(self):
        command = [sys.executable, '-B', str(SCRIPT), 'init', '--ledger-dir', str(self.ledger)]
        result = subprocess.run(command, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.store / 'catalog.sqlite').is_file())
        self.env.pop('THESIS_STORE')
        result = subprocess.run(command, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / 'thesis-store/catalog.sqlite').is_file())
        self.assertFalse((Path.home() / 'thesis-store') == (self.root / 'thesis-store'))

    def test_no_ledger_register_and_sync(self):
        entry = self.entry('sim_runs')
        self.cli('register', entry, '--kind', 'sim_runs', '--no-ledger')
        self.assertFalse(self.ledger.exists())
        self.assertTrue((entry / 'artifacts.tsv').exists())
        self.assertEqual(self.query('SELECT COUNT(*) FROM sim_runs'), [(1,)])
        self.cli('sync', '--no-ledger')
        self.assertFalse(self.ledger.exists())
        self.ledger.mkdir()
        sentinel = self.ledger / 'sim_runs.tsv'
        sentinel.write_text('leave this ledger unchanged\n')
        before = (sentinel.read_bytes(), sentinel.stat().st_mtime_ns)
        self.cli('register', entry, '--kind', 'sim_runs', '--no-ledger')
        self.cli('sync', '--no-ledger')
        self.assertEqual((sentinel.read_bytes(), sentinel.stat().st_mtime_ns), before)

    def test_sync_preserves_producer_inventory_and_indexes_local_availability(self):
        entry = self.entry('builds')
        for name in ('kernel.xclbin', 'wave.vcd', 'bundle.tar.gz'):
            (entry / name).write_bytes(b'producer payload')
        self.cli('register', entry, '--kind', 'builds')
        index = entry / 'artifacts.tsv'
        os.utime(index, ns=(1234567890000000000, 1234567890000000000))
        before = (index.read_bytes(), index.stat().st_mtime_ns)
        for name in ('kernel.xclbin', 'wave.vcd', 'bundle.tar.gz'):
            (entry / name).unlink()
        (entry / 'new.log').write_text('not yet registered')
        for unused in range(2):
            self.cli('sync')
            self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns), before)
            rows = self.query("SELECT sha256,size_bytes,present_local FROM artifacts "
                              "WHERE rel_path IN ('kernel.xclbin','wave.vcd','bundle.tar.gz')")
            self.assertEqual(rows, [(hashlib.sha256(b'producer payload').hexdigest(), 16, 0)] * 3)
            self.assertEqual(self.query("SELECT COUNT(*) FROM artifacts WHERE rel_path='new.log'"), [(0,)])
        self.cli('verify', entry)
        self.cli('sync', '--refresh-artifacts')
        self.assertNotEqual(index.read_bytes(), before[0])
        self.assertEqual(self.query("SELECT present_local FROM artifacts WHERE rel_path='new.log'"), [(1,)])
        self.cli('register', entry, '--kind', 'builds')
        self.assertTrue(index.exists())

    def test_consecutive_metadata_pulls_transfer_no_files(self):
        entry = self.entry('builds')
        (entry / 'kernel.xclbin').write_bytes(b'heavy payload')
        self.cli('register', entry, '--kind', 'builds')
        destination = self.root / 'mirror'
        config = self.root / 'empty.env'
        config.write_text('# Offline configuration\n')
        command = ['bash', str(SCRIPT.with_name('pull_store.sh')), '--remotes-env', str(config),
                   '--local-source', str(self.store), '--local-store', str(destination),
                   '--ledger-dir', str(self.root / 'mirror-ledger')]
        for unused in range(2):
            result = subprocess.run(command, env=self.env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        index = destination / 'builds' / entry.name / 'artifacts.tsv'
        self.assertEqual(index.read_bytes(), (entry / 'artifacts.tsv').read_bytes())
        self.assertEqual(index.stat().st_mtime_ns // 1000000000,
                         (entry / 'artifacts.tsv').stat().st_mtime_ns // 1000000000)
        # A third dry transfer itemizes every file rsync would send after both syncs.
        result = subprocess.run(['rsync', '-rltni', '--include=*/', '--include=*.tsv',
                                 '--include=*.json', '--exclude=*', str(self.store) + '/',
                                 str(destination) + '/'], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(line.startswith('>f') for line in result.stdout.splitlines()), result.stdout)


if __name__ == '__main__':
    unittest.main()
