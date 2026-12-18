#!/usr/bin/env bash
# Non-interactive snapshots; follow never attaches to or controls the job.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
if [[ -f "$root/env.sh" ]]; then
    set -a
    source "$root/env.sh"
    set +a
fi
exec python3 - "$@" <<'PY'
import argparse
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

# This self-contained payload also runs on a remote Python 3.8 installation.
PAYLOAD = r'''
import os
from pathlib import Path
import re
import subprocess
import sys

store, work, lines, session, follow, kill = sys.argv[1:]
store, work = Path(store).expanduser(), Path(work).expanduser()
def call(args):
    try:
        return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)
    except FileNotFoundError:
        return None

if kill:
    result = call(['tmux', 'kill-session', '-t', '=' + kill])
    if result is None or result.returncode:
        sys.exit('ERROR: session does not exist or cannot be killed: ' + kill)
    print('Terminated session: ' + kill)
    sys.exit(0)
print('=== Active tmux sessions ===', flush=True)
result = call(['tmux', 'ls'])
print(result.stdout.strip() if result and result.returncode == 0 else 'No active sessions')
print('=== Heavy processes: PID ELAPSED %CPU %MEM COMMAND ===', flush=True)
result = call(['ps', '-eo', 'pid=,etime=,pcpu=,pmem=,comm=,args='])
found = False
if result and result.returncode == 0:
    for row in result.stdout.splitlines():
        fields = row.split(None, 5)
        if len(fields) >= 5 and re.fullmatch(r'(bambu|vivado|v\+\+|vcs|verilator)(?:[-.].*)?', Path(fields[4]).name, re.I):
            print(' '.join(fields[:4]) + ' ' + (fields[5] if len(fields) == 6 else fields[4]))
            found = True
if not found:
    print('No heavy processes found' if result and result.returncode == 0 else 'Process listing unavailable')
candidates = []
for base, pattern in ((store / 'builds', '*/build.log'),
                      (store / 'vendor_sims', '*/vcs.log'),
                      (work / 'vivado', '**/*.log'), (work / 'vcs', '**/*.log')):
    for path in base.glob(pattern):
        if session and session not in path.parts and path.stem != session and session not in path.name:
            continue
        try:
            if path.is_file():
                candidates.append((path.stat().st_mtime_ns, str(path)))
        except OSError:
            continue
if not candidates:
    print('No matching build/VCS log found', flush=True)
    sys.exit(1 if follow == '1' else 0)
path = max(candidates)[1]
print('=== Log: ' + path + ' ===', flush=True)
args = ['tail', '-n', lines]
if follow == '1':
    args.append('-F')
try:
    sys.exit(subprocess.call(args + ['--', path]))
except KeyboardInterrupt:
    sys.exit(0)
'''

p = argparse.ArgumentParser(description='Non-interactive tmux/build status; never attaches.')
p.add_argument('--remote', action='store_true')
p.add_argument('--host')
p.add_argument('--remote-store')
p.add_argument('--remote-work-root')
p.add_argument('--lines', type=int, default=20)
p.add_argument('--session')
p.add_argument('--follow', '-f', action='store_true')
p.add_argument('--kill', metavar='SESSION')
p.add_argument('--dry-run', action='store_true')
a = p.parse_args()
if a.lines <= 0:
    p.error('--lines must be positive')
for value in (a.session, a.kill):
    if value is not None and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', value):
        p.error('Invalid session name')
if a.kill and (a.session or a.follow):
    p.error('--kill conflicts with --session/--follow')
if not a.remote and any((a.host, a.remote_store, a.remote_work_root)):
    p.error('Remote overrides require --remote')
host = a.host or os.environ.get('FERRANDI_HOST', '')
if a.remote:
    if not re.fullmatch(r'(?:[A-Za-z0-9_][A-Za-z0-9_.-]*@)?[A-Za-z0-9_][A-Za-z0-9_.-]*', host):
        p.error('Set FERRANDI_HOST or --host to an SSH target')
    store = a.remote_store or os.environ.get('FERRANDI_STORE')
    work = a.remote_work_root or os.environ.get('FERRANDI_WORK_ROOT')
    if not store or not work:
        p.error('Remote mode requires FERRANDI_STORE and FERRANDI_WORK_ROOT or overrides')
else:
    store = os.environ.get('THESIS_STORE') or '~/thesis-store'
    work = os.environ.get('WORK_ROOT') or os.environ.get('TMPDIR') or '/tmp'
command = ['python3', '-c', PAYLOAD, store, work, str(a.lines), a.session or '',
           '1' if a.follow else '0', a.kill or '']
if a.remote:
    command = ['ssh', '-T', host, ' '.join(shlex.quote(x) for x in command)]
if a.dry_run:
    print(' '.join(shlex.quote(x) for x in command))
else:
    try:
        sys.exit(subprocess.call(command))
    except KeyboardInterrupt:
        sys.exit(0)
PY
