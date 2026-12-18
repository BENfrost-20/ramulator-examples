"""Offline status CLI, transport quoting and read-only/control behavior."""
import ast
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'status.sh'


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        scripts = self.root / 'scripts'
        scripts.mkdir()
        self.script = scripts / 'status.sh'
        shutil.copyfile(str(SCRIPT), str(self.script))
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.calls = self.root / 'calls'
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                        THESIS_STORE=str(self.root / 'store'), WORK_ROOT=str(self.root / 'work'),
                        STATUS_CALLS=str(self.calls))
        for key in ('FERRANDI_HOST', 'FERRANDI_STORE', 'FERRANDI_WORK_ROOT'):
            self.env.pop(key, None)
        self.fake('tmux', 'printf "%s\\n" "$*" >> "$STATUS_CALLS"\n'
                  'case "$1" in ls) exit 1;; kill-session) [ "$3" = "=exists" ];; esac\n')
        self.fake('ps', 'echo "12 01:23 80.0 2.0 vivado vivado -mode batch"\n'
                  'echo "13 00:01 0.0 0.0 sh sh unrelated"\n')
        self.fake('ssh', 'echo "SSH executed unexpectedly" >&2\nexit 99\n')

    def fake(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body)
        path.chmod(0o755)

    def cli(self, *args, ok=True):
        result = subprocess.run(['bash', str(self.script)] + list(args), env=self.env,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def test_validation(self):
        self.cli('--help')
        for args in (('--unknown',), ('--lines', '0'), ('--lines', 'x'), ('--lines',),
                     ('--session', '../bad'), ('--kill', '-bad'), ('--kill', 'x', '-f'),
                     ('--kill', 'x', '--session', 'x'), ('--host', 'mock-target'),
                     ('--remote',), ('--remote', '--host', '-bad')):
            self.cli(*args, ok=False)
        self.assertFalse(self.calls.exists())

    def test_local_dry_run_follow_and_kill(self):
        for args in ((), ('--follow', '--session', 'build-1', '--lines', '3'), ('--kill', 'exists')):
            command = shlex.split(self.cli('--dry-run', *args).stdout)
            self.assertEqual(command[:2], ['python3', '-c'])
            ast.parse(command[2], feature_version=(3, 8))
            self.assertNotIn('attach', command[2])
            if '--follow' in args:
                self.assertEqual(command[-3:], ['build-1', '1', ''])
            if '--kill' in args:
                self.assertEqual(command[-1], 'exists')
        self.assertFalse(self.calls.exists())

    def test_remote_env_and_overrides_quoted(self):
        (self.root / 'env.sh').write_text('FERRANDI_HOST=mock-target\n'
            'FERRANDI_STORE="/path/to/remote store"\nFERRANDI_WORK_ROOT=/path/to/work\n')
        command = shlex.split(self.cli('--remote', '--dry-run').stdout)
        self.assertEqual(command[:3], ['ssh', '-T', 'mock-target'])
        payload = shlex.split(command[3])
        self.assertEqual(payload[3:5], ['/path/to/remote store', '/path/to/work'])
        command = shlex.split(self.cli('--remote', '--dry-run', '--host', 'mock-override',
            '--remote-store', "/path/to/quoted ' store", '--remote-work-root', '/path/to/other',
            '--kill', 'exists').stdout)
        self.assertEqual(command[2], 'mock-override')
        self.assertEqual(shlex.split(command[3])[3:5], ["/path/to/quoted ' store", '/path/to/other'])
        self.assertEqual(shlex.split(command[3])[-1], 'exists')
        self.assertFalse(self.calls.exists())

    def test_snapshot_latest_and_session_focus(self):
        older = self.root / 'store/builds/build-1/build.log'
        newer = self.root / 'work/vivado/build-2/linked/tool/vivado.log'
        session = self.root / 'work/vcs/tmux/my-session.log'
        for n, path in enumerate((older, session, newer)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('first\nsecond\nlast\n')
            os.utime(path, (100 + n, 100 + n))
        result = self.cli('--lines', '1')
        self.assertIn(str(newer), result.stdout)
        self.assertIn('No active sessions', result.stdout)
        self.assertIn('12 01:23 80.0 2.0 vivado -mode batch', result.stdout)
        self.assertNotIn('unrelated', result.stdout)
        self.assertNotIn('first', result.stdout)
        self.assertIn(str(session), self.cli('--session', 'my-session').stdout)
        self.assertIn('No matching', self.cli('--session', 'missing').stdout)
        self.cli('--session', 'missing', '-f', ok=False)
        self.assertNotIn('kill-session', self.calls.read_text())

    def test_follow_and_explicit_kill(self):
        log = self.root / 'work/vcs/tmux/exists.log'
        log.parent.mkdir(parents=True)
        log.write_text('live')
        self.fake('tail', 'printf "%s\\n" "$*" >> "$STATUS_CALLS"\n')
        self.cli('--follow', '--session', 'exists', '--lines', '7')
        self.assertIn('-n 7 -F -- ' + str(log), self.calls.read_text())
        self.assertNotIn('kill-session', self.calls.read_text())
        self.cli('--kill', 'exists')
        self.assertIn('kill-session -t =exists', self.calls.read_text())
        self.cli('--kill', 'missing', ok=False)


if __name__ == '__main__':
    unittest.main()
