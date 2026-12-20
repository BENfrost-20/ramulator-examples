"""Offline exporter contract tests; no vendor licensing, tools or fake memory."""
import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location('exporter', Path(__file__).resolve().parents[1] / 'export_vcs_kernel.py')
exporter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(exporter)


def prepared_fixture(root, kernel='memory_benchmark', width=2):
    root.mkdir(parents=True)
    ports = ['input wire ap_clk', 'input wire ap_rst_n']
    for suffix, (direction, _) in exporter.AXI.items():
        bits = exporter.signal_width(suffix, ident=width)
        ports.append('%s wire [%d:0] m_axi_0_%s' % (direction, bits - 1, suffix))
    for name, direction, bits in exporter.CONTROL:
        ports.append('%s wire [%d:0] s_axi_control_%s' % (direction, bits - 1, name))
    module = 'memory_benchmark' if kernel == 'memory_benchmark' else 'memory_probe'
    (root / 'fpga_kernel.sv').write_text('module fpga_kernel(' + ','.join(ports) + ');\n' + module + ' core();\nendmodule\n')
    for name in ('control.sv', 'drain.sv', module + '.v', 'panda_libtech.v', 'helper.v'):
        (root / name).write_text('// Offline inspection fixture, not executable kernel RTL.\n')
    (root / 'tb_ignored.sv').write_text('// Testbench must not be copied.\n')
    return root


class ExporterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.prepared = prepared_fixture(self.root / 'prepared/rtl')
        self.lib = self.root / 'lib'
        self.lib.mkdir()
        (self.lib / 'synopsys_sim.setup').write_text('WORK > DEFAULT\n')

    def test_profiles_and_overrides(self):
        for board, memory in [('xcu55c', 'hbm'), ('xcu280', 'hbm'), ('xcu280', 'ddr'), ('xcu250', 'ddr')]:
            with self.subTest(board=board, memory=memory):
                p, path = exporter.load_profile(board, memory)
                self.assertEqual(p['vivado_release'], '2022.2')
                self.assertNotIn('BOARD_INTERFACE', json.dumps(p))
                custom = self.root / 'custom.json'
                p['profile_id'] += '_custom'
                custom.write_text(json.dumps(p))
                self.assertEqual(exporter.load_profile(board, memory, custom)[0]['profile_id'], p['profile_id'])
                with self.assertRaises(ValueError):
                    exporter.load_profile('xcu280' if board != 'xcu280' else 'xcu55c', memory, custom)
        for pair in [('xcu55c', 'ddr'), ('xcu250', 'hbm')]:
            with self.assertRaises(ValueError):
                exporter.load_profile(*pair)

    def test_profile_invariants(self):
        profile, _ = exporter.load_profile('xcu55c', 'hbm')
        for section, key, value in [('clocks', 'kernel_period_ps', 1), ('memory_ip', 'axi_data_width', 512),
                                     ('address_map', 'memory_base_addr', 1)]:
            p = json.loads(json.dumps(profile))
            p[section][key] = value
            with self.assertRaises(ValueError):
                exporter.validate_profile(p)
        profile['memory_ip']['config']['CONFIG.C0_CLOCK_BOARD_INTERFACE'] = 'bad'
        with self.assertRaises(ValueError):
            exporter.validate_profile(profile)

    def test_prepared_detection(self):
        for kernel in ('memory_benchmark', 'memory_probe_single'):
            for width in (1, 2):
                root = prepared_fixture(self.root / (kernel + str(width)) / 'prepared/rtl', kernel, width)
                info = exporter.inspect_prepared(root.parent.parent)
                self.assertEqual((info['kernel'], info['axi_id_width']), (kernel, width))
                self.assertEqual(len(info['sources']), 6)
                self.assertFalse(any('tb_ignored' in path for path in info['sources']))
        wrapper = self.prepared / 'fpga_kernel.sv'
        wrapper.write_text(wrapper.read_text().replace('[1:0] m_axi_0_awid', '[2:0] m_axi_0_awid'))
        with self.assertRaises(ValueError):
            exporter.inspect_prepared(self.prepared)

    def test_prepared_archive_and_traversal(self):
        archive = self.root / 'hacc-bundle.tar.gz'
        with tarfile.open(str(archive), 'w:gz') as handle:
            handle.add(str(self.prepared.parent), arcname='prepared')
        extracted = exporter.unpack_prepared(archive, self.root / 'unpacked')
        self.assertEqual(exporter.inspect_prepared(extracted)['kernel'], 'memory_benchmark')
        with tarfile.open(str(archive), 'w:gz') as handle:
            entry = tarfile.TarInfo('../escape')
            handle.addfile(entry)
        with self.assertRaises(ValueError):
            exporter.unpack_prepared(archive, self.root / 'unsafe')

    def test_data_driven_tcl_and_backends(self):
        for board, memory in [('xcu55c', 'hbm'), ('xcu280', 'hbm'), ('xcu280', 'ddr'), ('xcu250', 'ddr')]:
            out = self.root / (board + memory)
            result = exporter.export_kernel(board, memory, self.prepared, self.lib, 'vivado', '/tools/vcs/bin', out, emit_only=True)
            profile, path = exporter.load_profile(board, memory)
            script = (out / 'export_kernel.tcl').read_text()
            self.assertIn('set part {' + profile['part'] + '}', script)
            self.assertIn(profile['memory_ip']['vlnv'], script)
            self.assertNotIn('BOARD_INTERFACE', script)
            self.assertNotIn('2024.2', script)
            self.assertIn('open_example_project', script)
            self.assertIn('CONFIG.NUM_SI 2', script)
            self.assertNotIn('-of_objects [get_filesets sim_1]', script)
            self.assertIn('set_property top kernel_bridge_wrapper [get_filesets sim_1]', script)
            self.assertIn('set_property top sim_tb_top [get_filesets sim_1]', script)
            self.assertIn('assign_bd_address -offset 0x00000000 -range $aperture', script)
            self.assertIn('foreach master {S_DUT S_LOAD}', script)
            self.assertIn('-type clk -freq_hz $freq', script)
            for key, value in profile['memory_ip']['config'].items():
                self.assertIn('{%s} {%s}' % (key, value), script)
            self.assertEqual(result['profile_sha256'], exporter.digest(path))
            self.assertFalse(result['vendor_execution_verified'])
            backend = (out / ('tb_fpga_kernel_hbm.sv' if memory == 'hbm' else 'ddr4_kernel_wrapper.sv')).read_text()
            self.assertNotIn('@@', backend)
            self.assertIn('s_dut', backend)
            self.assertIn('s_load', backend)
            for name in ('arid', 'awid', 'rid', 'bid', 'wid'):
                self.assertNotIn('.M_MEM_' + name + '(', backend)
            self.assertIn("assign m.arid='0;", backend)
            self.assertIn("assign m.awid='0;", backend)
            self.assertIn('.LOCK_WIDTH(%d)' % (2 if memory == 'hbm' else 1), backend)
            if memory == 'hbm':
                self.assertEqual(profile['memory_ip']['axi_addr_width'], 33)
                self.assertIn('m.araddr[32:5]', backend)
            self.assertIn('M_MEM M00_AXI Master $native_protocol $native_width $native_addr 0', script)
            self.assertIn("3'd%d" % profile['memory_ip']['axi_size_code'], backend)
            if memory == 'hbm':
                self.assertIn('apb_complete_0', backend)
                self.assertIn('^m.wdata', backend)
            self.assertFalse((out / 'rtl/tb_ignored.sv').exists())

    def test_ddr_xci_override(self):
        p, _ = exporter.load_profile('xcu280', 'ddr')
        xci = self.root / 'verified.xci'
        xci.write_text(json.dumps(dict(ip_inst=dict(component_reference=p['memory_ip']['vlnv']))))
        exporter.validate_ddr_xci(xci, p)
        out = self.root / 'override'
        exporter.export_kernel('xcu280', 'ddr', self.prepared, self.lib, 'vivado', '/tools/vcs/bin', out, ddr_xci=xci, emit_only=True)
        self.assertIn('set ddr_xci {' + str(xci.resolve()) + '}', (out / 'export_kernel.tcl').read_text())
        with self.assertRaises(ValueError):
            exporter.validate_ddr_xci(xci, exporter.load_profile('xcu55c', 'hbm')[0])

    def example(self):
        names = set(exporter.AXI) - {'awuser', 'aruser', 'wuser', 'awregion', 'arregion', 'awqos', 'arqos'}
        connections = ',\n'.join('.axi_%s(c0_ddr4_s_axi_%s)' % (name, name) for name in sorted(names))
        return ('module example_top;\nparameter SIM_BYPASS_INIT_CAL="OFF";\n'
                'wire c0_ddr4_clk,c0_ddr4_aresetn,c0_init_calib_complete;\n'
                'ddr4_0 controller();\nddr4_v2_2_22_axi_tg_top #(.A(1)) traffic(\n' + connections + ');\nendmodule\n')

    def test_ddr_patcher_preserves_controller(self):
        source = self.example()
        patched = exporter.patch_ddr_example(source)
        self.assertIn('ddr4_0 controller();', patched)
        self.assertIn('ddr4_kernel_wrapper kernel_workload', patched)
        self.assertIn('.m_awaddr(c0_ddr4_s_axi_awaddr)', patched)
        self.assertNotIn('axi_tg_top', patched)
        accelerated = exporter.accelerate_ddr(patched, dict(parameter='SIM_BYPASS_INIT_CAL', value='FAST'))
        self.assertIn('SIM_BYPASS_INIT_CAL="FAST"', accelerated)
        for bad in (source + source, source.replace('c0_ddr4_s_axi_awaddr', 'missing_awaddr'), 'module wrong; endmodule'):
            with self.assertRaises(ValueError):
                exporter.patch_ddr_example(bad)

    def test_library_merge_and_scripts(self):
        out = self.root / 'export'
        out.mkdir()
        profile, _ = exporter.load_profile('xcu55c', 'hbm')
        info = exporter.inspect_prepared(self.prepared)
        for name in ('ip_export', 'bridge_export'):
            target = out / name / 'vcs'
            target.mkdir(parents=True)
            (target / 'run.sh').write_text('sim_lib_dir="vcs_lib"\nif [[ -e $sim_lib_dir ]]; then\n  rm -rf $sim_lib_dir\nfi\nvlogan input.v\nelaborate\nsimulate\n')
            (target / 'synopsys_sim.setup').write_text('xil_defaultlib : ' + str(out / 'vcs_lib/xil_defaultlib') + '\n')
            (target / 'init.mem').write_text('0001\n')
        cache_hash = exporter.digest(self.lib / 'synopsys_sim.setup')
        records = exporter.finalize_exports(out, profile, info, self.lib)
        self.assertIn('init.mem', records)
        self.assertEqual(records['init.mem']['sha256'], exporter.digest(out / 'init.mem'))
        for script in out.rglob('*.sh'):
            if script.name != 'run.sh':
                self.assertEqual(subprocess.call(['bash', '-n', str(script)]), 0)
        private = (out / 'ip_export/vcs/compile-private.sh').read_text()
        self.assertNotIn('rm -rf', private)
        self.assertIn('then\n  : # Shared private library tree retained\nfi', private)
        self.assertIn('vlogan -full64 ', private)
        self.assertNotIn('vlogan -full64 -licqueue', private)
        self.assertIn('-full64', (out / 'compile.sh').read_text())
        self.assertIn('-licqueue', (out / 'elaborate.sh').read_text())
        self.assertIn('"$@"', (out / 'simulate.sh').read_text())
        exporter.merge_maps(out)
        self.assertIn('OTHERS=' + str(self.lib / 'synopsys_sim.setup'), (out / 'synopsys_sim.setup').read_text())
        self.assertEqual(exporter.digest(self.lib / 'synopsys_sim.setup'), cache_hash)
        (out / 'bridge_export/vcs/init.mem').write_text('different\n')
        with self.assertRaises(ValueError):
            exporter.runtime_files([out / 'ip_export', out / 'bridge_export'], out)

    def test_vendor_glbl_mapping_and_compile_failures_all_profiles(self):
        # Match Vivado 2022.2: setup dispatches on $1, and compile pipes to tee.
        vendor = '''#!/bin/bash
sim_lib_dir="vcs_lib"
setup() {
  case $1 in
    -lib_map_path)
      printf 'xil_defaultlib : %s/xil_defaultlib\\nOTHERS=%s/synopsys_sim.setup\\n' "$sim_lib_dir" "$2" > synopsys_sim.setup
      ;;
    -noclean_files) ;;
  esac
  if [[ -e $sim_lib_dir ]]; then
    rm -rf $sim_lib_dir
  fi
  mkdir -p "$sim_lib_dir/xil_defaultlib"
}
compile() {
  vlogan -work xil_defaultlib vendor_top.v 2>&1 | tee -a vlogan.log
  vlogan -work xil_defaultlib glbl.v 2>&1 | tee -a vlogan.log
}
run() {
  setup "$1" "$2"
  compile
}
run "$1" "$2"
'''
        bindir = self.root / 'mock-bin'
        bindir.mkdir()
        compiler = bindir / 'vlogan'
        compiler.write_text('#!' + sys.executable + '\n' + '''import json, os, sys
from pathlib import Path
args = sys.argv[1:]
library = args[args.index('-work') + 1]
mapping = Path('synopsys_sim.setup')
if not mapping.is_file() or library + ' : ' not in mapping.read_text():
    sys.exit(17)
if os.environ.get('FAIL_VENDOR_COMPILE') and 'vendor_top.v' in args:
    sys.exit(23)
with open(os.environ['COMPILE_RECORDS'], 'a') as stream:
    stream.write(json.dumps(dict(library=library, args=args, cwd=os.getcwd())) + '\\n')
''')
        compiler.chmod(0o755)
        for board, memory in (('xcu55c', 'hbm'), ('xcu280', 'hbm'),
                              ('xcu280', 'ddr'), ('xcu250', 'ddr')):
            with self.subTest(board=board, memory=memory):
                out = self.root / (board + '-' + memory)
                out.mkdir()
                profile, _ = exporter.load_profile(board, memory)
                for name in ('ip_export', 'bridge_export'):
                    folder = out / name / 'vcs'
                    folder.mkdir(parents=True)
                    (folder / 'run.sh').write_text(vendor)
                    (folder / 'glbl.v').write_text('module glbl; endmodule\n')
                info = exporter.inspect_prepared(self.prepared)
                exporter.finalize_exports(out, profile, info, self.lib)
                records = out / 'compile-records.jsonl'
                env = dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ['PATH'],
                           COMPILE_RECORDS=str(records))
                result = subprocess.run(['bash', str(out / 'compile.sh')], env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                self.assertEqual(result.returncode, 0, result.stdout)
                calls = [json.loads(line) for line in records.read_text().splitlines()]
                glbl = [call for call in calls if 'glbl.v' in call['args']]
                self.assertEqual(len(glbl), 2)
                elaborate = shlex.split((out / 'elaborate.sh').read_text().splitlines()[-1])
                self.assertIn('xil_defaultlib.glbl', elaborate)
                self.assertTrue(all(call['library'] == 'xil_defaultlib' for call in calls))
                mapping = (out / 'synopsys_sim.setup').read_text()
                self.assertIn('WORK > xil_defaultlib', mapping)
                self.assertIn('xil_defaultlib : ' + str(out / 'vcs_lib/xil_defaultlib'), mapping)
                top = 'tb_fpga_kernel_hbm' if memory == 'hbm' else 'sim_tb_top'
                self.assertEqual([arg for arg in elaborate if arg.startswith('xil_defaultlib.')],
                                 ['xil_defaultlib.' + top, 'xil_defaultlib.glbl'])
                if memory == 'hbm':
                    self.assertIn(str(out / (top + '.sv')), calls[-1]['args'])
                # The vendor owns sim_tb_top for DDR4; the harness is compiled at root.
                self.assertIn(str(out / 'fpga_kernel_harness.sv'), calls[-1]['args'])
                for script in out.rglob('*.sh'):
                    subprocess.run(['bash', '-n', str(script)], check=True)
                before = records.read_text()
                result = subprocess.run(['bash', str(out / 'compile.sh')],
                                        env=dict(env, FAIL_VENDOR_COMPILE='1'),
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                self.assertEqual(result.returncode, 23, result.stdout)
                self.assertEqual(records.read_text(), before)

    def test_shared_harness_contract(self):
        text = (exporter.TEMPLATES / 'fpga_kernel_harness.sv').read_text()
        for name in ('CASE_NAME', 'KERNEL', 'MODE', 'WORDS', 'OPS', 'STRIDE', 'SEED', 'N', 'RESULTS_FILE', 'AXI_FILE', 'VCD_FILE'):
            self.assertIn(name + '=%', text)
        for address in ("8'h54", "8'h80", "8'h84", "8'h88", "8'h8c"):
            self.assertIn(address, text)
        self.assertIn('words+32', text)
        self.assertIn('state=xorshift32(state); step=', text)
        self.assertIn('load_axi.bvalid', text)
        self.assertIn('load_axi.rvalid', text)
        self.assertIn('dut_axi.arvalid && dut_axi.arready', text)
        self.assertIn('dut_axi.awvalid && dut_axi.awready', text)

    def test_vendor_compile_only_with_forwarded_arguments(self):
        source = ('sim_lib_dir="vcs_lib"\n'
                  'compile() {\n echo compile\n}\n'
                  'elaborate() {\n echo UNEXPECTED_ELABORATION\n}\n'
                  'simulate() {\n echo UNEXPECTED_SIMULATION\n}\n'
                  'run() {\n compile\n elaborate "$@"\n simulate "$@"\n}\nrun "$@"\n')
        script = self.root / 'compile-private.sh'
        script.write_text(exporter.preserve_libraries(source, self.root / 'vcs_lib'))
        result = subprocess.check_output(['bash', str(script), '+CASE_NAME=test'], universal_newlines=True)
        self.assertEqual(result.strip(), 'compile')

    def test_analysis_options_and_axi_lock_width(self):
        source = 'sim_lib_dir="vcs_lib"\nvhdlan -work xil_defaultlib reset.vhd\nvlogan -work xil_defaultlib glbl.v\n'
        private = exporter.preserve_libraries(source, self.root / 'libraries')
        self.assertIn('vhdlan -full64 -work', private)
        self.assertNotIn('-licqueue', private)
        self.assertEqual(exporter.signal_width('arlock', protocol='AXI3'), 2)
        self.assertEqual(exporter.signal_width('awlock', protocol='AXI4'), 1)


if __name__ == '__main__':
    unittest.main()
