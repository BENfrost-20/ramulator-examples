"""Exercise real rsync local transfers without SSH or real artifact stores."""

import csv
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]


class PullStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='pull store ')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / 'source'
        self.local = self.root / 'local'
        self.ledger = self.root / 'ledger'
        self.config = self.root / 'remotes.env'
        self.config.write_text('# Empty offline configuration\n')
        self.env = dict(os.environ, HOME=str(self.root))
        for key in ('THESIS_STORE', 'FERRANDI_SSH', 'FERRANDI_STORE'):
            self.env.pop(key, None)
        # Fail loudly if a regression accidentally tries a remote transport.
        binaries = self.root / 'bin'
        binaries.mkdir()
        for name in ('ssh', 'scp'):
            path = binaries / name
            path.write_text('#!/bin/sh\necho "NETWORK FORBIDDEN IN OFFLINE TEST" >&2\nexit 99\n')
            path.chmod(0o755)
        self.env['PATH'] = str(binaries) + os.pathsep + os.environ['PATH']
        self.entry = self.source / 'builds/build-1'
        self.entry.mkdir(parents=True)
        for kind in ('hw_runs', 'sim_runs', 'vendor_sims'):
            (self.source / kind).mkdir()
        (self.entry / 'manifest.json').write_text(json.dumps({
            'build_id': 'build-1', 'date_utc': '2026-12-18T00:00:00Z', 'board': 'mock-board'}))
        for name in ('kernel.xclbin', 'kernel.xo', 'wave.vcd', 'wave.vcd.zst',
                     'trace.fst', 'checkpoint.dcp', 'bundle.tar.gz', 'summary.tsv',
                     'timing.rpt', 'notes.txt', 'build.log', 'details.json', 'README.md', 'data.csv'):
            (self.entry / name).write_text('offline fixture\n')
        (self.entry / 'host').write_text('#!/bin/sh\nexit 0\n')
        (self.entry / 'host').chmod(0o755)
        self.catalog('--store', self.source, '--ledger-dir', self.root / 'source-ledger', 'sync')

    def catalog(self, *args, success=True):
        result = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'catalog.py'), *map(str, args)],
                                env=self.env, text=True, capture_output=True)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def pull(self, *args, local_source=True, success=True):
        command = ['/bin/bash', str(SCRIPTS / 'pull_store.sh'), '--remotes-env', str(self.config),
                   '--local-store', str(self.local), '--ledger-dir', str(self.ledger)]
        if local_source:
            command.extend(['--local-source', str(self.source)])
        result = subprocess.run([*command, *map(str, args)], env=self.env, text=True, capture_output=True)
        if success:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('ERROR:', result.stderr)
        self.assertNotIn('NETWORK FORBIDDEN', result.stderr)
        return result

    def test_metadata_filters_catalog_and_remote_artifacts(self):
        self.pull('--meta-only')
        entry = self.local / 'builds/build-1'
        for name in ('manifest.json', 'artifacts.tsv', 'summary.tsv', 'timing.rpt',
                     'notes.txt', 'build.log', 'details.json', 'README.md', 'data.csv'):
            self.assertTrue((entry / name).is_file(), name)
        for name in ('kernel.xclbin', 'kernel.xo', 'wave.vcd', 'wave.vcd.zst',
                     'trace.fst', 'checkpoint.dcp', 'bundle.tar.gz', 'host'):
            self.assertFalse((entry / name).exists(), name)
        with sqlite3.connect(self.local / 'catalog.sqlite') as db:
            self.assertEqual(db.execute('SELECT build_id,local_state FROM builds').fetchall(),
                             [('build-1', 'partial')])
            self.assertEqual(db.execute("SELECT present_local FROM artifacts WHERE rel_path='kernel.xclbin'").fetchall(), [(0,)])
        self.assertIn('build-1', (self.ledger / 'builds.tsv').read_text())
        self.pull('--verify')

    def test_full_entry_updates_catalog_and_verifies(self):
        self.pull()
        self.pull('--entry', 'builds/build-1', '--full')
        entry = self.local / 'builds/build-1'
        self.assertEqual((entry / 'kernel.xclbin').read_bytes(), (self.entry / 'kernel.xclbin').read_bytes())
        self.assertTrue(os.access(entry / 'host', os.X_OK))
        with sqlite3.connect(self.local / 'catalog.sqlite') as db:
            self.assertEqual(db.execute('SELECT local_state FROM builds').fetchall(), [('local',)])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM artifacts WHERE present_local=0').fetchall(), [(0,)])
        with (self.ledger / 'builds.tsv').open() as handle:
            self.assertEqual(list(csv.DictReader(handle, delimiter='\t'))[0]['local_state'], 'local')
        self.catalog('verify', entry)

    def test_full_kind_all_and_no_sync(self):
        self.pull('--kind', 'builds', '--full', '--verify', '--no-sync')
        self.assertTrue((self.local / 'builds/build-1/kernel.xclbin').is_file())
        self.assertFalse((self.local / 'catalog.sqlite').exists())
        self.assertFalse(self.ledger.exists())
        self.pull('--all', '--full', '--verify')
        for kind in ('builds', 'hw_runs', 'sim_runs', 'vendor_sims'):
            self.assertTrue((self.local / kind).is_dir())
        self.assertTrue((self.local / 'catalog.sqlite').is_file())

    def snapshot(self):
        return {str(path.relative_to(self.root)): (path.read_bytes(), path.stat().st_mtime_ns)
                for location in (self.local, self.ledger) for path in location.rglob('*') if path.is_file()}

    def test_dry_run_creates_nothing_and_preserves_existing_index(self):
        result = self.pull('--dry-run')
        self.assertIn(' -n ', result.stdout)
        self.assertFalse(self.local.exists())
        self.assertFalse(self.ledger.exists())
        self.pull()
        before = self.snapshot()
        self.pull('--entry', 'builds/build-1', '--full', '--dry-run', '--verify')
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.local / 'builds/build-1/kernel.xclbin').exists())

    def test_bad_arguments_and_missing_or_placeholder_config(self):
        for entry in ('builds', 'builds/', 'builds/..', 'builds/a/b', '../escape', '/builds/a', 'wrong/id'):
            with self.subTest(entry=entry):
                self.pull('--entry', entry, '--full', success=False)
        self.assertIn('FERRANDI_SSH', self.pull(local_source=False, success=False).stderr)
        self.config.write_text('FERRANDI_SSH="user@ferrandi-host"\nFERRANDI_STORE="/path/to/remote/thesis-store"\n')
        self.assertIn('placeholder', self.pull(local_source=False, success=False).stderr)
        for args in (('--full',), ('--kind', 'wrong', '--full'), ('--entry',),
                     ('--full', '--meta-only', '--all'), ('--unknown',)):
            with self.subTest(args=args):
                self.pull(*args, success=False)
        self.assertFalse(self.local.exists())
        self.assertFalse(self.ledger.exists())

    def test_config_loaded_and_cli_override_wins(self):
        self.config.write_text('THESIS_STORE="' + str(self.root / 'unused') + '"\n')
        self.pull('--entry', 'builds/build-1', '--full')
        self.assertFalse((self.root / 'unused').exists())
        self.assertTrue((self.local / 'catalog.sqlite').exists())

    def test_full_verifies_before_reindexing(self):
        (self.entry / 'kernel.xclbin').write_text('tampered after inventory')
        result = self.pull('--entry', 'builds/build-1', '--full', success=False)
        self.assertIn('SHA256 mismatch', result.stderr)
        self.assertFalse((self.local / 'catalog.sqlite').exists())


if __name__ == '__main__':
    unittest.main()
