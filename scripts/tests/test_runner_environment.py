"""Offline wrapper loading and stale tmux environment regression coverage."""
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('detached', ROOT / 'scripts/detached.py')
detached = importlib.util.module_from_spec(spec)
spec.loader.exec_module(detached)


class RunnerEnvironmentTests(unittest.TestCase):
    def test_vcs_wrapper_clean_environment_and_cli_precedence(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'repo'
            scripts = root / 'scripts'
            scripts.mkdir(parents=True)
            for name in ('05_run_vcs.sh', 'run_vcs.py', 'export_vcs_kernel.py'):
                shutil.copyfile(ROOT / 'scripts' / name, scripts / name)
            (root / 'fpga').mkdir()
            shutil.copytree(ROOT / 'scripts/vcs', scripts / 'vcs')
            for name in ('prepare.py', 'abi.json'):
                shutil.copyfile(ROOT / 'fpga' / name, root / 'fpga' / name)
            simlib = Path(temp) / 'simlib'
            simlib.mkdir()
            (simlib / 'synopsys_sim.setup').touch()
            (root / 'env.sh').write_text(
                'VCS_SIMLIB_DIR=' + shlex.quote(str(simlib)) + '\n'
                'VCS_VIVADO=/example/vivado\nVCS_HOME=/example/vcs\n'
                'THESIS_STORE=' + shlex.quote(temp + '/store') + '\n'
                'WORK_ROOT=' + shlex.quote(temp + '/work') + '\n')
            env = {'PATH': str(Path(sys.executable).parent) + ':/usr/bin:/bin'}
            cmd = ['/usr/bin/env', '-i'] + [k + '=' + v for k, v in env.items()]
            cmd += ['bash', str(scripts / '05_run_vcs.sh'), '--board', 'xcu55c',
                    '--memory', 'hbm', '--case', 'probe', '--dry-run']
            result = subprocess.run(cmd, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout)
            self.assertEqual(plan['simlib'], str(simlib.resolve()))
            self.assertEqual(plan['vivado'], '/example/vivado')
            self.assertEqual(plan['vcs_bin'], '/example/vcs/bin')
            result = subprocess.run(cmd + ['--vivado', '/cli/vivado', '--vcs-bin', '/cli/vcs',
                                           '--simlib', str(simlib)], text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout)
            self.assertEqual(plan['vivado'], '/cli/vivado')
            self.assertEqual(plan['vcs_bin'], '/cli/vcs')

    def test_all_detached_wrappers_replace_stale_environment(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'scripts').mkdir()
            keys = ('VCS_SIMLIB_DIR', 'VCS_HOME', 'BAMBU_HLS', 'RAMULATOR2_DIR',
                    'THESIS_STORE', 'WORK_ROOT')
            snapshot = dict(PATH=os.environ['PATH'], **{k: 'current ' + k for k in keys})
            for wrapper in ('02_run_hls.sh', '03_run_calibration.sh',
                            '04_build_fpga.sh', '05_run_vcs.sh'):
                path = root / 'scripts' / wrapper
                path.write_text('#!/bin/bash\nexec ' + shlex.quote(sys.executable) +
                                ' -c ' + shlex.quote('import os,json; print(json.dumps(dict(os.environ)))'))
                cmd = detached.command(root, wrapper, [], snapshot)
                result = subprocess.run(cmd, shell=True, env={'PATH': '/usr/bin:/bin',
                                         'VCS_HOME': 'stale', 'STALE_ONLY': 'bad'},
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                env = json.loads(result.stdout)
                for key in keys:
                    self.assertEqual(env[key], snapshot[key])
                self.assertNotIn('STALE_ONLY', env)
                if wrapper.startswith('05'):
                    self.assertEqual(env['VCS_TARGET_ARCH'], 'amd64')
