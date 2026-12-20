"""Exercise orchestration offline, keeping the real external catalog boundary."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('build_fpga', ROOT / 'scripts/build_fpga.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.platform = self.root / 'platform.xpfm'
        self.platform.touch()
        self.args = ['--board', 'xcu55c', '--memory', 'hbm', '--case', 'memory_benchmark', '--platform', str(self.platform), '--store', str(self.root / 'store'), '--work-root', str(self.root / 'work'), '--no-tmux']
        self.env = mock.patch.dict(os.environ, {'FPGA_JOBS': '4'}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.real_run = subprocess.run
        self.commands = []
        self.command_envs = []
        self.fail_phase = None

    def fake_run(self, command, **kwargs):
        command = list(map(str, command))
        self.commands.append(command)
        self.command_envs.append(dict(kwargs.get('env', {})))
        if 'register' in command:
            return self.real_run(command, **kwargs)
        if '--out' in command:
            Path(command[command.index('--out') + 1]).write_text(json.dumps({'repo': {'commit': 'testcommit'}, 'tools': {'bambu': {'revision': 'testrev'}}}))
        scratch = Path(kwargs['cwd'])
        out = scratch / 'out'
        prepared = out / 'prepared-1'
        if '--stop-after' in command:
            stage = command[command.index('--stop-after') + 1]
            if stage == 'generate':
                out.mkdir()
                self.assertIn('--env', command)
                config = Path(command[command.index('--env') + 1]).read_text()
                self.assertIn(str(self.root / 'work/vivado'), config)
                self.assertNotIn(str(ROOT / '.fpga'), config)
            elif stage == 'prepare':
                prepared.mkdir()
                (prepared / 'manifest.json').write_text('{}')
            elif stage == 'package':
                (prepared / 'fpga_kernel.xo').write_text('xo')
        if 'package' in command:
            (prepared / 'fpga_kernel.xo').write_text('xo')
        if 'link' in command:
            linked = scratch / 'linked'
            linked.mkdir()
            (linked / 'fpga_kernel.xclbin').write_text('xclbin')
            (linked / '_x').mkdir()
            (linked / '_x/private.json').write_text('{}')
            (linked / 'checkpoint.dcp').write_text('checkpoint')
        if 'bundle' in command:
            payload = scratch / 'payload'
            payload.mkdir()
            metadata = dict(board='xcu55c', memory={'m_axi_0': 'HBM[0]'}, platform_receipt_shell='test_shell', tool_release='2022.2', xclbin={'interface_uuid': 'ABCD-1234'})
            (payload / 'manifest.json').write_text(json.dumps(metadata))
            (payload / 'fpga_kernel.xclbin').write_text('xclbin')
            (payload / 'build.py').write_text('# portable host builder\n')
            (payload / 'oracle').mkdir()
            (payload / 'oracle/case.hpp').write_text('// oracle\n')
            if any('--ila-ac' in cmd for cmd in self.commands):
                (payload / 'fpga_kernel.ltx').write_text('probes')
            with tarfile.open(command[command.index('--output') + 1], 'w:gz') as archive:
                for file in payload.iterdir():
                    archive.add(str(file), arcname=file.name)
        phase = 'link' if 'link' in command else None
        return subprocess.CompletedProcess(command, 7 if phase == self.fail_phase and phase else 0)

    def test_argument_validation(self):
        for args in ([], ['--board', 'unknown'], ['--board', 'xcu55c', '--memory', 'ddr', '--case', 'memory_benchmark']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises((SystemExit, ValueError)):
                module.main(args)

    def test_platform_receipt_defaults_and_override(self):
        profiles = json.loads((ROOT / 'fpga/profiles/boards.json').read_text())
        profiles['xcu280']['resources'].append('DDR[0]')
        profile_path = self.root / 'verified-profiles.json'
        profile_path.write_text(json.dumps(profiles))
        cases = [('xcu55c', 'hbm', 'u55c-2022.2.json'),
                 ('xcu280', 'hbm', 'u280-hbm-2022.2.json'),
                 ('xcu280', 'ddr', 'u280-ddr-2022.2.json'),
                 ('xcu250', 'ddr', 'u250-ddr-2022.2.json')]
        for board, memory, receipt in cases:
            for override in (False, True):
                with self.subTest(board=board, memory=memory, override=override), mock.patch.dict(os.environ):
                    os.environ.pop('FPGA_PLATFORM_RECEIPT', None)
                    os.environ['FPGA_PROFILE'] = str(profile_path)
                    expected = str(self.root / 'custom receipt.json') if override else str(ROOT / 'fpga/profiles' / receipt)
                    if override:
                        os.environ['FPGA_PLATFORM_RECEIPT'] = expected
                    args = self.args[:]
                    args[args.index('--board') + 1] = board
                    args[args.index('--memory') + 1] = memory
                    tag = board + '-' + memory + ('-override' if override else '-default')
                    self.commands = []
                    self.command_envs = []
                    with mock.patch.object(module.subprocess, 'run', side_effect=self.fake_run):
                        self.assertEqual(module.main(args + ['--tag', tag]), 0)
                    for command, env in zip(self.commands, self.command_envs):
                        if 'link' in command or 'bundle' in command:
                            self.assertEqual(env['FPGA_PLATFORM_RECEIPT'], expected)
                    config = next((self.root / 'work/vivado').glob('*-' + tag + '/build.env.sh'))
                    result = self.real_run(['bash', '-c', 'source "$1"; printf "%s" "$FPGA_PLATFORM_RECEIPT"',
                                            'receipt-test', str(config)], stdout=subprocess.PIPE, text=True, check=True)
                    self.assertEqual(result.stdout, expected)

    def test_dry_run_no_writes_or_tools(self):
        before = sorted((ROOT / '.fpga').glob('*'))
        with mock.patch.object(module.subprocess, 'run', side_effect=AssertionError('No tool calls')), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(module.main(self.args + ['--dry-run']), 0)
        self.assertFalse((self.root / 'store').exists())
        self.assertFalse((self.root / 'work').exists())
        self.assertEqual(before, sorted((ROOT / '.fpga').glob('*')))

    def build(self, *extra):
        with mock.patch.object(module.subprocess, 'run', side_effect=self.fake_run):
            code = module.main(self.args + list(extra))
        entry = next((self.root / 'store/builds').iterdir())
        return code, entry, json.loads((entry / 'manifest.json').read_text())

    def test_base_and_ila_catalog_and_hacc(self):
        ledger_before = {p: p.read_bytes() for p in (ROOT / 'ledger').glob('*.tsv')}
        for variant in ([], ['--ila']):
            # Separate output IDs via a tag; no real vendor tools are launched.
            code, entry, data = self.build(*(variant + ['--tag', 'ila' if variant else 'base']))
            if variant:
                entry = next(p for p in (self.root / 'store/builds').iterdir() if p.name.endswith('-ila-ila'))
                data = json.loads((entry / 'manifest.json').read_text())
            self.assertEqual(code, 0)
            self.assertEqual(data['has_ila'], bool(variant))
            self.assertEqual(data['platform_shell'], 'test_shell')
            self.assertEqual(data['interface_uuid'], 'abcd1234')
            self.assertEqual(data['timing']['jobs'], 4)
            for key in ('total_time_s', 'hls_time_s', 'impl_time_s', 'phases_s'):
                self.assertIn(key, data['timing'])
            self.assertFalse(list(entry.rglob('*.dcp')))
            self.assertFalse(list(entry.rglob('_x')))
            self.assertTrue((entry / 'oracle/case.hpp').exists())
            with mock.patch.dict(os.environ, HACC_USER='testaccount', HACC_DOMAIN='example.invalid', THESIS_STORE=str(self.root / 'store')):
                result = self.real_run(['bash', str(ROOT / 'scripts/hacc_run.sh'), 'run', '--remotes-env', str(self.root / 'absent'), '--node', 'fpga', '--booking', 'test-booking', '--build', entry.name, '--dry-run'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        with sqlite3.connect(str(self.root / 'store/catalog.sqlite')) as db:
            self.assertEqual(db.execute('select count(*) from builds').fetchone()[0], 2)
        self.assertEqual(ledger_before, {p: p.read_bytes() for p in (ROOT / 'ledger').glob('*.tsv')})
        self.assertTrue(all('--no-ledger' in cmd for cmd in self.commands if 'register' in cmd))

    def test_failed_build_is_registered(self):
        self.fail_phase = 'link'
        code, entry, data = self.build()
        self.assertEqual(code, 7)
        self.assertEqual(data['status'], 'failed')
        self.assertIn('ERROR:', (entry / 'build.log').read_text())
        with sqlite3.connect(str(self.root / 'store/catalog.sqlite')) as db:
            self.assertEqual(db.execute('select count(*) from builds').fetchone()[0], 1)

    def test_adapter_log2_flag_forwarding_and_manifest(self):
        for enabled in (False, True):
            self.commands = []
            tag = 'fixed' if enabled else 'unfixed'
            flags = ['--tag', tag] + (['--fix-adapter-log2'] if enabled else [])
            code, _, _ = self.build(*flags)
            self.assertEqual(code, 0)
            entry = next((self.root / 'store/builds').glob('*-' + tag))
            data = json.loads((entry / 'manifest.json').read_text())
            self.assertIs(data['fix_adapter_log2'], enabled)
            driver_commands = [cmd for cmd in self.commands if str(ROOT / 'fpga/build.sh') in cmd]
            self.assertEqual(len(driver_commands), 3)
            self.assertEqual([cmd[cmd.index('--stop-after') + 1] for cmd in driver_commands],
                             ['generate', 'prepare', 'package'])
            for command in self.commands:
                self.assertEqual('--fix-adapter-log2' in command,
                                 enabled and command in driver_commands)

    def test_job_precedence_and_thread_cap(self):
        a = module.parser().parse_args(self.args + ['--jobs', '16'])
        env, maps, extra = module.configure(a)
        self.assertEqual(a.jobs, 16)
        with mock.patch.object(module.subprocess, 'run', side_effect=self.fake_run):
            module.execute(a, env, maps, extra)
        driver = next(cmd for cmd in self.commands if '--threads' in cmd)
        self.assertEqual(driver[driver.index('--threads') + 1], '8')

    def test_python38_syntax(self):
        import ast
        ast.parse((ROOT / 'scripts/build_fpga.py').read_text(), feature_version=(3, 8))

    def test_receipt_and_source_exports(self):
        cases = [
            ('default', {}, str(ROOT / 'fpga/bambu-receipt.json')),
            ('override', {'FPGA_TOOLCHAIN_RECEIPT': str(self.root / 'custom receipt.json')},
             str(self.root / 'custom receipt.json')),
            ('source', {'FPGA_BAMBU_SOURCE': str(self.root / 'custom source')}, None),
            ('both', {'FPGA_BAMBU_SOURCE': str(self.root / 'custom source'),
                      'FPGA_TOOLCHAIN_RECEIPT': str(self.root / 'custom receipt.json')},
             str(self.root / 'custom receipt.json')),
        ]
        for tag, settings, expected in cases:
            with self.subTest(tag=tag), mock.patch.dict(os.environ):
                os.environ.pop('FPGA_TOOLCHAIN_RECEIPT', None)
                os.environ.pop('FPGA_BAMBU_SOURCE', None)
                os.environ.update(settings)
                self.build('--tag', tag)
                config = next((self.root / 'work/vivado').glob('*-' + tag + '/build.env.sh'))
                result = self.real_run(
                    ['bash', '-c', 'source "$1"; printf "%s\\n%s" "${FPGA_TOOLCHAIN_RECEIPT-unset}" "${FPGA_BAMBU_SOURCE-unset}"',
                     'receipt-test', str(config)],
                    env=dict(os.environ), stdout=subprocess.PIPE, text=True, check=True)
                receipt, source = result.stdout.split('\n')
                self.assertEqual(receipt, expected if expected is not None else 'unset')
                self.assertEqual(source, settings.get('FPGA_BAMBU_SOURCE', 'unset'))




class TmuxTests(BuildTests):
    def test_detach_launches_full_wrapper(self):
        a = module.parser().parse_args([arg for arg in self.args if arg != '--no-tmux'] + ['--detach', '--session', 'offline-test'])
        env, maps, extra = module.configure(a)
        commands = []
        def fake(command, **kwargs):
            commands.append(command)
            return subprocess.CompletedProcess(command, 1 if 'has-session' in command else 0)
        stale = self.root / 'work/vivado/tmux/offline-test-launch.sh'
        stale.parent.mkdir(parents=True)
        stale.write_text('STALE LAUNCHER CONTENT\n')
        with mock.patch.object(module.subprocess, 'run', side_effect=fake), mock.patch.object(sys, 'argv', ['build_fpga.py'] + self.args[:-1] + ['--detach', '--session', 'offline-test']):
            self.assertEqual(module.execute(a, env, maps, extra), 0)
        launcher = (self.root / 'work/vivado/tmux/offline-test-launch.sh').read_text()
        self.assertIn('04_build_fpga.sh', launcher)
        self.assertIn('--no-tmux', launcher)
        self.assertNotIn('STALE LAUNCHER CONTENT', launcher)
        self.assertNotIn('--detach', launcher)
        self.assertIn('new-session', commands[-1])
        self.assertFalse((self.root / 'store').exists())

    def test_live_session_preserves_launcher(self):
        a = module.parser().parse_args([arg for arg in self.args if arg != '--no-tmux'] + ['--session', 'offline-test'])
        env, maps, extra = module.configure(a)
        launcher = self.root / 'work/vivado/tmux/offline-test-launch.sh'
        launcher.parent.mkdir(parents=True)
        launcher.write_text('ACTIVE LAUNCHER\n')
        with mock.patch.object(module.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
            with self.assertRaisesRegex(ValueError, 'tmux session already exists'):
                module.execute(a, env, maps, extra)
        self.assertEqual(run.call_args[0][0][1:], ['has-session', '-t', '=offline-test'])
        self.assertEqual(launcher.read_text(), 'ACTIVE LAUNCHER\n')

    def test_pin_failure_registered(self):
        original = self.fake_run
        def fail_pin(command, **kwargs):
            result = original(command, **kwargs)
            return subprocess.CompletedProcess(command, 3) if '--strict-pin' in command else result
        with mock.patch.object(module.subprocess, 'run', side_effect=fail_pin):
            self.assertEqual(module.main(self.args), 3)
        entry = next((self.root / 'store/builds').iterdir())
        self.assertEqual(json.loads((entry / 'manifest.json').read_text())['status'], 'failed')

class ReportSequenceTests(unittest.TestCase):
    setUp = BuildTests.setUp

    def test_report_check_between_link_and_bundle_all_targets(self):
        import shlex
        profiles = json.loads((ROOT / 'fpga/profiles/boards.json').read_text())
        profiles['xcu280']['resources'].append('DDR[0]')
        profile = self.root / 'profiles.json'
        profile.write_text(json.dumps(profiles))
        for board, memory in (('xcu55c', 'hbm'), ('xcu280', 'hbm'),
                              ('xcu280', 'ddr'), ('xcu250', 'ddr')):
            args = list(self.args)
            args[1], args[3] = board, memory
            output = io.StringIO()
            with mock.patch.dict(os.environ, FPGA_PROFILE=str(profile)), contextlib.redirect_stdout(output):
                self.assertEqual(module.main(args + ['--dry-run']), 0)
            commands = [shlex.split(line) for line in output.getvalue().splitlines()
                        if ' --' in line and not line.startswith('Build environment:')]
            phases = []
            for command in commands:
                if '--stop-after' in command:
                    phases.append(command[command.index('--stop-after') + 1])
                elif 'link' in command:
                    phases.append('link')
                elif str(ROOT / 'scripts/check_link_reports.py') in command:
                    phases.append('report-check')
                    self.assertIn('--period-ns', command)
                    self.assertEqual(command[command.index('--period-ns') + 1], '10')
                elif 'bundle' in command:
                    phases.append('bundle')
            self.assertEqual(phases, ['generate', 'prepare', 'package', 'link', 'report-check', 'bundle'])


if __name__ == '__main__':
    unittest.main()
