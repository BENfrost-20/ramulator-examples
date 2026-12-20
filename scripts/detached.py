"""Launch wrappers with a snapshot independent of the tmux server environment."""
import os
import re
import shlex
import subprocess
import sys


def command(root, wrapper, args, env=None):
    snapshot = dict(os.environ if env is None else env)
    if wrapper == '05_run_vcs.sh':
        snapshot['VCS_TARGET_ARCH'] = 'amd64'
    values = [key + '=' + value for key, value in sorted(snapshot.items())
              if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key)]
    return ' '.join(shlex.quote(x) for x in
                    ['/usr/bin/env', '-i'] + values +
                    ['bash', str(root / 'scripts' / wrapper)] + list(args))


def launch(root, wrapper, argv, work_root, session):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', session):
        raise ValueError('Invalid tmux session name')
    tmux = os.environ.get('FPGA_TMUX_BIN', 'tmux')
    if subprocess.run([tmux, 'has-session', '-t', '=' + session],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        raise ValueError('tmux session already exists: ' + session)
    dest = work_root / 'tmux'
    dest.mkdir(parents=True, exist_ok=True)
    args = list(sys.argv[1:] if argv is None else argv)
    args.remove('--detach')
    cmd = command(root, wrapper, args)
    cmd += ' > ' + shlex.quote(str(dest / (session + '.log'))) + ' 2>&1'
    return subprocess.call([tmux, 'new-session', '-d', '-s', session, cmd])
