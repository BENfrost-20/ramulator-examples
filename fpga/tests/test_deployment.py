import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from fpga.catalog import registry,select,SMALL
from fpga.prepare import AXI,ABI,BENCHMARK_REGISTERS,layout,ports,verify,render_wrapper,bounded_log2
from fpga.hostgen import write as hostgen
from fpga.run import board,receipt,registers


def fixture(banked=False):
    info=layout(registry()['memory_probe_banked' if banked else 'memory_probe_single'])
    p={'clock':('input',1),'reset':('input',1),'start_port':('input',1),'done_port':('output',1),'idle_port':('output',1),'data':('input',32),'n':('input',32)}
    for i in range(info['banks']):
        prefix='m_axi_'+str(i);p[prefix]=('output',1)
        p.update({prefix+'_'+s:(d,31 if banked and s in ('araddr','awaddr') else 2 if banked and s in ('arid','rid','awid','bid') else w) for s,(d,w) in AXI.items()})
    body='\n'.join(f'{d} '+(f'[{w-1}:0] ' if w>1 else '')+n+';' for n,(d,w) in p.items())
    return 'module memory_probe('+','.join(p)+');\n'+body+"\nalways @(posedge clock) if(reset == 1'b0) begin end\nendmodule",info


class DeploymentTests(unittest.TestCase):
    def test_registry_preserves_recipe(self):
        cases=registry();self.assertEqual(len(cases),144)
        flags=cases['t06_byte_lanes']['flags']
        self.assertIn('-DPATTERN=6',flags);self.assertIn('--compiler=I386_CLANG13',flags)
        self.assertIn('--bus-pipelined',flags)
        self.assertEqual(cases['smoke_axi_1ch']['clock_period_ns'],10)
        self.assertEqual(len(select()),2)
        self.assertEqual(len(select(all_supported=True)),9)
        self.assertIn('memory_benchmark', SMALL)
    def test_imported_upstream_factories_preserve_case_names_and_flags(self):
        import importlib
        registered = registry()
        for suite in ('polybench', 'machsuite'):
            recipes = importlib.import_module(suite + '.cases')
            expected = list(recipes.cases())
            actual = {name for name, case in registered.items() if case['suite'] == suite}
            self.assertEqual(actual, {case['name'] for case in expected})
            for case in expected:
                with self.subTest(suite=suite, case=case['name']):
                    self.assertEqual(registered[case['name']]['flags'],
                                     [*recipes.COMMON_FLAGS, *case['flags']])

    def test_selection_never_substitutes(self):
        with self.assertRaisesRegex(ValueError,'not yet implemented'): select(['t10_*'])
        with self.assertRaisesRegex(ValueError,'No registered case'): select(['typo'])
        self.assertEqual([c['name'] for c in select(['t0[23]*'])],['t02_single_read','t03_read_after_write'])
    def test_contract_rejects_unknown_port_width_reset(self):
        text,info=fixture();p,prefix=verify(text,info);self.assertEqual(prefix,['m_axi_0'])
        for old,new in [('input reset;','input [1:0] reset;'),("1'b0","1'b1"),('output [31:0] m_axi_0_wdata;','output [63:0] m_axi_0_wdata;')]:
            with self.assertRaises(ValueError):verify(text.replace(old,new),info)
    def test_benchmark_contract_and_portable_host(self):
        case = registry()['memory_benchmark']
        probe, _ = fixture()
        declarations = ports(probe, 'memory_probe')
        del declarations['n']
        declarations['data'] = ('input', 64)
        for name in ('araddr', 'awaddr'):
            declarations['m_axi_0_' + name] = ('output', 64)
        declarations.update({name.lower(): ('input', 32)
                             for name in ('WORDS', 'OPERATIONS', 'STRIDE', 'SEED', 'MODE')})
        declarations['return_port'] = ('output', 32)
        body = '\n'.join(f'{direction} [{width-1}:0] {name};'
                         for name, (direction, width) in declarations.items())
        text = ('module memory_benchmark(' + ','.join(declarations) + ');\n' + body
                + "\nalways @(posedge clock) if(reset == 1'b0) begin end\nendmodule")
        info = layout(case)
        actual, masters = verify(text, info)
        for invalid in (text.replace('output [31:0] return_port;', 'output [15:0] return_port;'),
                        text.replace('input [31:0] seed;', 'input [30:0] seed;')):
            with self.assertRaisesRegex(ValueError, 'differs from supported contract'):
                verify(invalid, info)
        wrapper = render_wrapper(info, actual, masters)
        self.assertIn('.BENCHMARK(1)', wrapper)
        self.assertIn('.mode(benchmark_args[128+:32])', wrapper)
        self.assertIn('.return_port(benchmark_result)', wrapper)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            registers(dict(info, axi_ports=masters), output)
            files = hostgen(case, info, output)
            self.assertIn('oracle/fpga/calibration/benchmark/hacc_host.hpp', files)
            self.assertIn('FPGA_MEMORY_BENCHMARK', (output/'case.hpp').read_text())
            register_file = (output/'registers.tcl').read_text()
            self.assertIn(f'address_offset {BENCHMARK_REGISTERS["CHECKSUM"]}', register_file)

    def test_hardware_generation_needs_no_ramulator_config(self):
        from types import SimpleNamespace
        from fpga.run import generate
        from fpga.prepare import layout
        case=registry()['t02_single_read']
        with tempfile.TemporaryDirectory() as td:
            args=SimpleNamespace(board='xcu250',output=td)
            def fake_run(argv,out,log):
                hls=out/'hls';hls.mkdir()
                (hls/(layout(case)['top']+'.v')).write_text('Generated tool fixture; not RTL simulation')
                (hls/'panda_libtech.v').write_text('Fixture dependency')
            with patch.dict(os.environ,{'CLOCK_PERIOD_NS':'10'},clear=True),patch('fpga.run.verify_bambu',return_value={'revision':'fixture'}),patch('fpga.run.capture',return_value={'exit_code':0,'output':'fixture'}),patch('fpga.run.run',side_effect=fake_run):
                generate(case,args)
            receipt=json.loads((Path(td)/case['name']/'generation.json').read_text())
            self.assertEqual(receipt['period_ns'],10)
            self.assertIn('--clock-period=10.0',receipt['argv'])
            self.assertFalse(any('ramulator' in flag.lower() for flag in receipt['argv']))
            self.assertTrue((Path(td)/case['name']/'snapshot/inputs/micro/pattern.c').is_file())

    def test_high_physical_addresses_and_compaction(self):
        for banked in (False,True):
            text,info=fixture(banked);p,prefix=verify(text,info)
            wrapper=render_wrapper(info,p,prefix)
            self.assertIn('[63:0] m_axi_0_araddr',wrapper)
            logical=info['logical_base']//info['banks']
            self.assertIn(f"64'h{logical:016x}",wrapper)
        # Independent byte-wise forward/inverse at all stripe boundaries.
        for size in [0,1,255,256,257,511,512,513,2052]:
            source=bytes((i*17)%256 for i in range(size));banks=[bytearray(),bytearray()]
            for i,x in enumerate(source): banks[(i//256)%2].append(x)
            for i,x in enumerate(source):
                local=(i//512)*256+i%256
                self.assertEqual(banks[(i//256)%2][local],x)
            self.assertEqual(sum(map(len,banks)),size)
    def test_incomplete_board_fails_without_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'boards.json';path.write_text('{}')
            with patch.dict(os.environ,{'FPGA_PROFILE':str(path)}):
                with self.assertRaisesRegex(ValueError,'add deployment metadata'):board('xcu55c')
            path.write_text(json.dumps({'xcu55c':dict(vendor='intel',part='x',tools='x',memory_kind='DDR',resources=[],platform_env='X',model_ip='x')}))
            with patch.dict(os.environ,{'FPGA_PROFILE':str(path)}):
                with self.assertRaisesRegex(ValueError,'technically unsupported'):board('xcu55c')
    def test_xclbin_topology_is_not_index_assumption(self):
        src=(ROOT/'fpga/host/host.cpp').read_text()
        self.assertIn('get_mems()',src);self.assertIn('get_index()',src)
        self.assertNotIn('group_id(',src)
    def test_native_cpp_pack_alias_and_guards(self):
        # Exercise real shared host packing code on random byte lengths, partial
        # stripes and unaligned tails, plus multiple pointer aliasing in one slab.
        with tempfile.TemporaryDirectory() as td:
            out=Path(td);src=out/'test.cpp'
            src.write_text(r'''#include "buffers.hpp"
#include <cassert>
int main(){for(unsigned n=0;n<4097;++n){Bytes b(n);for(unsigned i=0;i<n;++i)b[i]=(i*31+n)&255;for(unsigned banks:{1,2}){auto p=pack(b,banks);assert(unpack(p,n)==b);for(unsigned i=0;i<n;++i)assert(p[(i/256)%banks][(i/(256*banks))*256+i%256]==b[i]);}}
Bytes slab(4096,0xa5);auto* a=slab.data()+256;auto* alias=a+4;alias[0]=17;assert(a[4]==17&&slab[255]==0xa5&&slab[512]==0xa5);
bool failed=false;try{unpack({Bytes(1),Bytes(1)},513);}catch(...){failed=true;}assert(failed);}
''')
            subprocess.run(['c++','-std=c++17','-I'+str(ROOT/'fpga/host'),str(src),'-o',str(out/'test')],check=True)
            subprocess.run([out/'test'],check=True)
    def test_oracle_checks_original_micro(self):
        with tempfile.TemporaryDirectory() as td:
            case=registry()['t03_read_after_write'];info=layout(case);hostgen(case,info,td)
            header=(Path(td)/'case.hpp').read_text()
            self.assertIn('/micro/check.c',header);self.assertIn('/micro/pattern.c',header)
            self.assertEqual(info['buffers']['in'][2],'inout')
    def test_register_metadata_uses_abi(self):
        with tempfile.TemporaryDirectory() as td:
            text,info=fixture();info['axi_ports']=['m_axi_0'];registers(info,Path(td))
            t=(Path(td)/'registers.tcl').read_text()
            self.assertIn('address_offset '+str(ABI['registers']['CORE_CYCLES']),t)
            self.assertIn('ASSOCIATED_BUSIF',t)


class ProvenanceTests(unittest.TestCase):
    def test_actual_banner_shape_abbreviated_full_and_unknown(self):
        from fpga.provenance import banner_revision
        self.assertEqual(banner_revision('Version: PandA 2026.11 - Revision 6103a06d6-dev/ramulator-memory-clock'),'6103a06d6')
        self.assertEqual(banner_revision('Version: PandA - Revision '+('a'*40)+'-main'),'a'*40)
        self.assertIsNone(banner_revision('Version: PandA - Revision unknown-trunk'))
    def test_single_active_ferrandi_pin(self):
        config=json.loads((ROOT/'fpga/toolchain.json').read_text())
        revision='6103a06d60b10b47a9e398d450a804ba4ffb2b95'
        self.assertEqual(config['bambu']['revision'],revision)
        self.assertEqual(config['hardware_accepted_revisions'],[revision])
        self.assertEqual(config['bambu']['ref'],'dev/ramulator-memory-clock')
        self.assertEqual(config['ramulator2']['revision'],'8a4abd44eb03e0cb1b4a2aa2034888b92330de37')
        self.assertEqual(config['ramulator2']['version'],'2.1')
        self.assertIsNone(config['bambu']['binary_sha256'])
        self.assertIsNone(config['ramulator2']['library_sha256'])
        self.assertEqual(config['ramulator2']['verified_installs'],{
            '2582d748b1aacee8bca69f6a73f77cb40e89e23a36ae14d78067bd114bf4f348': {
                'build_evidence': 'Verified from sim-memory-clock.gV1q9me0/ramulator-revision and simulation.sha256 on ferrandi-1'}})
        self.assertNotIn('files',config['bambu'])
        self.assertNotIn('files',config['ramulator2'])

if __name__=='__main__': unittest.main()
