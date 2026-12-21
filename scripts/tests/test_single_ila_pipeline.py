"""Offline single-ILA orchestration and directional alignment checks."""
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from scripts.extract_ila import alignment, serial, extract
from fpga.calibration.benchmark.ila_single import probes, suite_trace

ROOT = Path(__file__).resolve().parents[2]


class SinglePipelineTests(unittest.TestCase):
    def test_unified_cli_forwards_cases_and_hardware_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build = root / 'build'
            build.mkdir()
            (build / 'manifest.json').write_text(json.dumps(dict(board='xcu280', memory='hbm',
                platform_shell='fixture', interface_uuid='1234', tool_release='2022.2',
                ila_variant='u280-hbm-single-suite')))
            env = dict(os.environ, HACC_USER='testaccount', HACC_DOMAIN='example.invalid')
            command = [sys.executable, str(ROOT / 'scripts/hacc_run.py'), 'ila',
                '--node', 'hacc-legacy-01', '--booking', '123', '--build', str(build),
                '--store', str(root / 'store'), '--dry-run', '--cases', 'repeat,byte-write',
                '--hw-server', 'localhost:3121', '--hw-device', 'debug_bridge_0',
                '--vivado-bin', '/fixture/vivado/bin']
            result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('--cases repeat,byte-write', result.stdout)
            self.assertIn('--hw-server localhost:3121', result.stdout)
            self.assertIn('--vivado-bin /fixture/vivado/bin', result.stdout)
            self.assertFalse((root / 'store').exists())
            command[command.index('--cases') + 1] = 'repeat,unknown'
            result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Invalid or duplicate single-ILA cases', result.stderr)

    def test_extract_raw_csv_vcd_write_ack_and_profile_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / 'run'
            raw = run / 'byte-write/ila'
            raw.mkdir(parents=True)
            fields = probes.suite_a_fields()
            def pack(**state):
                word = 0
                for name, width in reversed(fields):
                    word = (word << width) | state.get(name, int(name == 'resetn'))
                return word
            samples = [[pack(), 0, 0, 0, 0, 0, 0] for _ in range(2048)]
            for i, sample in enumerate(samples):
                sample[2] = ((i - 11) // 255 + 1) % 2 if i >= 11 else 0
            samples[384][1] = 1
            samples[410][0] = pack(awvalid=1, awready=1, awaddr=0x80000000,
                wvalid=1, wready=1, wlast=1, wdata=42, wstrb=1)
            samples[470][0] = pack(bvalid=1, bready=1)
            for sample in samples[472:]:
                sample[0] = pack(drain_done=1)
            def frame(start, native, flags=0, last=0, marker=0, level=0):
                word = native | flags << 16 | last << 22 | marker << 23 | level << 24
                samples[start][3] = 1
                for j in range(13):
                    samples[start+j][4:6] = [(word >> (2*j)) & 1, (word >> (2*j+1)) & 1]
            frame(30, 47, marker=1, level=1)
            frame(285, 1194, marker=1)
            frame(460, 1848, flags=0b01100, last=1)
            frame(480, 1906, flags=0b10000)
            frame(540, 2342, marker=1, level=1)
            frame(795, 3489, marker=1)
            with (raw / 'single.csv').open('w', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(['Sample in Buffer'] + list(suite_trace.COLUMNS))
                writer.writerow(['Radix - UNSIGNED'] + ['HEX'] * 7)
                writer.writerows([i] + [format(v, 'x') for v in sample] for i, sample in enumerate(samples))
            with (raw / 'single.vcd').open('w') as stream:
                for i, name in enumerate(suite_trace.COLUMNS):
                    stream.write('$var wire 512 p{} {} $end\n'.format(i, name))
                for stamp, sample in enumerate(samples):
                    stream.write('#{}\n'.format(stamp))
                    for i, value in enumerate(sample):
                        stream.write('b{:b} p{}\n'.format(value, i))
            (run / 'byte-write/byte-write.csv').write_text(
                'mode,status,logical_reads,logical_writes,core_cycles,drain_cycles\n'
                'byte-write,pass,0,1,79,87\n')
            (run / 'manifest.json').write_text(json.dumps(dict(memory='hbm', selected_cases=['byte-write'])))
            (run / 'clock-periods.tsv').write_text('tap\tperiod_ns\nA\t10\nC\t{}\n'.format(20/9))
            (run / 'marker-path.tsv').write_text('corner\tdatapath_ns\nmin\t1\nmax\t2\n')
            for corner in ('min', 'max'):
                (run / ('marker-' + corner + '.rpt')).write_text('clock uncertainty -0.25\n')
            output = Path(tmp) / 'decoded'
            extract(run, output, None)
            with (output / 'transactions.tsv').open() as stream:
                tx, = csv.DictReader(stream, delimiter='\t')
            self.assertAlmostEqual(float(tx['L_A_ns']), 600)
            self.assertAlmostEqual(float(tx['C_W_to_B_ns']), 58 * 20/9)
            with (output / 'directions.tsv').open() as stream:
                directions = list(csv.DictReader(stream, delimiter='\t'))
            self.assertEqual(len(directions), 4)
            self.assertEqual({r['direction'] for r in directions}, {'write_forward', 'write_return'})
            self.assertEqual(json.loads((output / 'manifest.json').read_text())['configuration_id'], 'hbm-native-100939')
            samples[512][6] = 1
            with self.assertRaisesRegex(ValueError, 'overflow'):
                suite_trace.summarize(samples, dict(mode='byte-write', core_cycles=79,
                    drain_cycles=87, logical_reads=0, logical_writes=1), (10, 20/9))

    def test_write_ack_uses_both_independent_request_channels(self):
        events = [dict(channel='aw', cycle=5), dict(channel='w', cycle=8, wlast=1),
                  dict(channel='b', cycle=21)]
        self.assertEqual(serial(events, 'cycle'), [('write', 5, 8, 21)])
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            serial(events[1:], 'cycle')

    def test_marker_bounds_reject_ambiguity_and_missing_uncertainty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'marker-path.tsv').write_text('corner\tdatapath_ns\nmin\t1\nmax\t2\n')
            for corner in ('min', 'max'):
                (root / ('marker-' + corner + '.rpt')).write_text('clock uncertainty -0.25\n')
            samples = [[0] * 7 for _ in range(600)]
            for i in range(11, 266):
                samples[i][2] = 1
            for start, level in [(30, 1), (290, 0)]:
                samples[start][3] = 1
                word = (1 << 23) | (level << 24)
                for j in range(13):
                    samples[start+j][4:6] = [(word >> (2*j)) & 1, (word >> (2*j+1)) & 1]
            decoded = dict(C=[dict(cycle=100), dict(cycle=200)], controller_markers=[
                dict(first_sync_cycle=45), dict(first_sync_cycle=1192)])
            lo, hi, evidence = alignment(samples, decoded, root, dict(A=10, C=20/9))
            self.assertLessEqual(lo, hi)
            self.assertEqual(len(evidence['anchors']), 2)
            decoded['controller_markers'][0]['first_sync_cycle'] = 101
            with self.assertRaisesRegex(ValueError, 'bracket'):
                alignment(samples, decoded, root, dict(A=10, C=20/9))
            for corner in ('min', 'max'):
                (root / ('marker-' + corner + '.rpt')).write_text('missing\n')
            with self.assertRaisesRegex(ValueError, 'uncertainty'):
                alignment(samples, decoded, root, dict(A=10, C=20/9))

    def test_automated_go_and_ddr_collect_with_selected_cases(self):
        for rearm in (False, True):
            with self.subTest(rearm=rearm), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                aid = root / 'ila-single'
                aid.mkdir()
                binaries = root / 'bin'
                binaries.mkdir()
                source = ROOT / 'fpga/calibration/benchmark/ila_single'
                shutil.copyfile(source / 'run-suite-hacc.sh', aid / 'run-suite-hacc.sh')
                shutil.copyfile(source / 'capture.tcl', aid / 'capture.tcl')
                (aid / 'clock-periods.tsv').write_text('tap\tperiod_ns\nA\t10\nC\t3.333\n')
                for name in ('marker-path.tsv', 'marker-min.rpt', 'marker-max.rpt'):
                    (aid / name).write_text('fixture\n')
                (aid / 'suite_trace.py').write_text('print("{}")\n')
                protocol = 'vio-arm-after-prefill; hold-readback-until-capture; vio-disarm'
                (root / 'manifest.json').write_text(json.dumps(
                    {'capture_protocol': protocol} if rearm else {}))
                def executable(name, code):
                    path = binaries / name
                    path.write_text('#!' + sys.executable + '\n' + code)
                    path.chmod(0o755)
                executable('ss', 'pass\n')
                executable('setsid', 'import os,sys\nos.execvp(sys.argv[1], sys.argv[1:])\n')
                for name in ('hw_server', 'xvc_pcie'):
                    executable(name, 'raise SystemExit("External server must bypass local services")\n')
                executable('vivado', '''import os,sys,time
from pathlib import Path
if '-version' in sys.argv:
    print('Vivado v2024.2'); raise SystemExit
out = Path(sys.argv[-1]); out.mkdir(parents=True)
case = out.parent.name
Path(case + '.armed').touch()
print('RAMCAL_SINGLE_ILA_ARMED', flush=True)
deadline = time.monotonic() + 8
while not Path(case + '.go').exists():
    if time.monotonic() > deadline: raise SystemExit('Missing automated go')
    time.sleep(.01)
(out / 'single.csv').write_text('raw csv')
(out / 'single.vcd').write_text('raw vcd')
Path(case + '.done').touch()
''')
                host = root / 'host'
                host.write_text('#!' + sys.executable + '''
import os,sys
from pathlib import Path
mode = sys.argv[4]
print('RAMCAL_TRACE_READY mode=' + mode, flush=True)
assert sys.stdin.readline().strip() == 'go'
assert Path(mode + '.armed').exists()
Path(mode + '.go').touch()
if os.environ.get('RAMCAL_TRACE_HOLD_READBACK'):
    print('RAMCAL_TRACE_DRAINED waiting for collect', flush=True)
    assert sys.stdin.readline().strip() == 'collect'
    assert Path(mode + '.done').exists()
Path(sys.argv[-1]).write_text('mode,status\\n' + mode + ',pass\\n')
print('PASS ' + mode, flush=True)
''')
                host.chmod(0o755)
                env = dict(os.environ, PATH=str(binaries)+os.pathsep+os.environ['PATH'],
                           HACC_VIVADO_BIN=str(binaries), HACC_HW_SERVER='fixture:1234')
                result = subprocess.run(['bash', str(aid / 'run-suite-hacc.sh'),
                    str(root / 'results'), '0000:01:00.1', 'repeat,byte-write'],
                    cwd=str(root), env=env, text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                with (root / 'results/capture-status.tsv').open() as stream:
                    statuses = list(csv.DictReader(stream, delimiter='\t'))
                self.assertEqual(statuses, [dict(mode=m, exit_code='0') for m in ('repeat', 'byte-write')])
                self.assertFalse((root / 'results/read4').exists())
                for mode in ('repeat', 'byte-write'):
                    self.assertTrue((root / ('results/' + mode + '/ila/single.vcd')).is_file())
