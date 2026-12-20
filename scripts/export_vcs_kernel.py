#!/usr/bin/env python3
"""Profile-driven Vivado 2022.2/VCS kernel exporter; no behavioral memory backend."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'scripts/vcs'
sys.path.insert(0, str(ROOT))
from fpga.prepare import AXI, CONTROL


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tcl(value):
    value = str(value)
    if any(c in value for c in '{}\n\r'):
        raise ValueError('Unsafe Tcl value')
    return '{' + value + '}'


def load_profile(board, memory, override=None):
    """The shipped profile catalog defines valid pairs, never Python board tables."""
    defaults = [json.loads(p.read_text()) for p in (TEMPLATES / 'profiles').glob('*.json')]
    if (board, memory) not in {(p['board'], p['memory']) for p in defaults}:
        raise ValueError('Impossible board/memory combination')
    path = Path(override).expanduser().resolve() if override else TEMPLATES / 'profiles' / (board + '_' + memory + '.json')
    p = json.loads(path.read_text())
    validate_profile(p)
    if (p['board'], p['memory']) != (board, memory):
        raise ValueError('Profile board/memory mismatch')
    return p, path


def validate_profile(p):
    validate_schema(p, json.loads((TEMPLATES / 'profile.schema.json').read_text()))
    for key in ('profile_id', 'board', 'memory', 'vivado_release', 'part', 'provenance',
                'clocks', 'memory_ip', 'smartconnect', 'address_map'):
        if key not in p:
            raise ValueError('Missing profile field: ' + key)
    if p['vivado_release'] != '2022.2':
        raise ValueError('Vivado 2022.2 is required')
    for key in ('profile_id', 'part'):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', p[key]):
            raise ValueError('Invalid profile identifier: ' + key)
    if not p['provenance']:
        raise ValueError('Profile provenance is required')
    ip, sc, clocks, address = (p[k] for k in ('memory_ip', 'smartconnect', 'clocks', 'address_map'))
    for key in ('kernel_mhz', 'kernel_period_ps', 'ref_mhz', 'ref_period_ps', 'memory_mhz'):
        value = clocks[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError('Invalid profile clock: ' + key)
    for name in ('kernel', 'ref'):
        if abs(clocks[name + '_mhz'] * clocks[name + '_period_ps'] - 1000000) > 1:
            raise ValueError('Inconsistent clock period')
    if ip['backend'] not in ('hbm', 'ddr4'):
        raise ValueError('Unsupported vendor backend')
    if (ip['backend'] == 'hbm') != (p['memory'] == 'hbm'):
        raise ValueError('Memory/backend mismatch')
    if ip['vlnv'].split(':')[2] != ip['backend']:
        raise ValueError('IP identity/backend mismatch')
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', ip['component_name']):
        raise ValueError('Invalid IP component name')
    for key in ('vlnv', 'config', 'use_example_project', 'axi_protocol', 'axi_data_width',
                'axi_addr_width', 'axi_id_width', 'beat_align_bytes', 'axi_size_code'):
        if key not in ip:
            raise ValueError('Missing memory_ip field: ' + key)
    for key in ('vlnv', 'slave_data_width', 'slave_addr_width', 'master_data_width',
                'master_addr_width', 'master_protocol', 'memory_clock_hz'):
        if key not in sc:
            raise ValueError('Missing smartconnect field: ' + key)
    for key in ('axi_data_width', 'axi_addr_width', 'axi_id_width', 'beat_align_bytes', 'axi_size_code'):
        if type(ip[key]) is not int or ip[key] <= 0:
            raise ValueError('Invalid native interface width')
    if ip['beat_align_bytes'] != ip['axi_data_width'] // 8 or 2 ** ip['axi_size_code'] != ip['beat_align_bytes']:
        raise ValueError('Native beat width mismatch')
    if (sc['master_data_width'], sc['master_addr_width'], sc['master_protocol']) != (
            ip['axi_data_width'], ip['axi_addr_width'], ip['axi_protocol']):
        raise ValueError('SmartConnect/native interface mismatch')
    if (sc['slave_data_width'], sc['slave_addr_width']) != (32, 64):
        raise ValueError('Prepared kernel adapter requires 32-bit data/64-bit addresses')
    if ip['backend'] == 'hbm':
        if ip['use_example_project']:
            raise ValueError('HBM uses its exported IP simulation model directly')
        period = clocks['memory_period_ps']
        if type(period) is not int or abs(period * clocks['memory_mhz'] - 1000000) > clocks['memory_mhz']:
            raise ValueError('Inconsistent HBM clock period')
    elif clocks['memory_period_ps'] is not None or not ip['use_example_project']:
        raise ValueError('DDR4 requires example-project memory models and the IP UI clock')
    elif 'simulation' not in ip:
        raise ValueError('DDR4 simulation calibration parameter must be documented')
    if not ip['config']:
        raise ValueError('Empty IP configuration')
    for key, value in ip['config'].items():
        if not key.startswith('CONFIG.') or 'BOARD_INTERFACE' in key or not isinstance(value, str):
            raise ValueError('Invalid/board-dependent IP configuration')
        tcl(key)
        tcl(value)
    for key in ('kernel_base_addr', 'memory_base_addr', 'guard_words'):
        if type(address[key]) is not int or address[key] < 0:
            raise ValueError('Invalid address map')
    if address['guard_words'] != 64 or address['kernel_base_addr'] < 4 * address['guard_words']:
        raise ValueError('Expected 64-word guards below buffer base')
    if address['memory_base_addr'] != address['kernel_base_addr']:
        raise ValueError('Non-identity address translation requires a reviewed backend')
    if address['kernel_base_addr'] % ip['beat_align_bytes']:
        raise ValueError('Unaligned slab base')
    if address['memory_base_addr'] >= 2 ** ip['axi_addr_width']:
        raise ValueError('Buffer outside native address aperture')


def validate_schema(value, schema, location='profile'):
    """Validate the documented schema's small dependency-free JSON Schema subset."""
    types = dict(object=lambda v: isinstance(v, dict), array=lambda v: isinstance(v, list),
                 string=lambda v: isinstance(v, str), integer=lambda v: type(v) is int,
                 number=lambda v: type(v) in (int, float), boolean=lambda v: type(v) is bool,
                 null=lambda v: v is None)
    allowed = schema.get('type', [])
    allowed = [allowed] if isinstance(allowed, str) else allowed
    if allowed and not any(types[kind](value) for kind in allowed):
        raise ValueError('Schema type mismatch: ' + location)
    if 'enum' in schema and value not in schema['enum']:
        raise ValueError('Schema enum mismatch: ' + location)
    if 'minimum' in schema and value < schema['minimum']:
        raise ValueError('Schema range mismatch: ' + location)
    if isinstance(value, dict):
        for key in schema.get('required', []):
            if key not in value:
                raise ValueError('Missing schema field: ' + location + '.' + key)
        properties = schema.get('properties', {})
        for key, child in value.items():
            rule = properties.get(key, schema.get('additionalProperties', {}))
            if isinstance(rule, dict):
                validate_schema(child, rule, location + '.' + key)


def unpack_prepared(path, destination):
    """Extract regular files/directories only; never links or traversal entries."""
    path = Path(path).expanduser().resolve()
    if path.is_file() and tarfile.is_tarfile(str(path)):
        destination.mkdir(parents=True, exist_ok=False)
        with tarfile.open(str(path)) as archive:
            members = archive.getmembers()
            for member in members:
                target = (destination / member.name).resolve()
                if (target != destination.resolve() and destination.resolve() not in target.parents) or not (member.isfile() or member.isdir()):
                    raise ValueError('Unsafe prepared archive member: ' + member.name)
            archive.extractall(str(destination), members=members)
        return destination
    return path


def inspect_prepared(path):
    path = Path(path).expanduser().resolve()
    candidates = [p for p in path.rglob('fpga_kernel.sv')
                  if not any(x in ('original', '.git', 'export', 'sim') for x in p.relative_to(path).parts)]
    if len(candidates) != 1:
        raise ValueError('Expected exactly one prepared fpga_kernel.sv')
    wrapper = candidates[0]
    text = re.sub(r'/\*.*?\*/|//[^\n]*', '', wrapper.read_text(), flags=re.S)
    ids = []
    for suffix in ('arid', 'awid', 'rid', 'bid'):
        match = re.findall(r'\b(?:input|output)\s+(?:(?:wire|logic|reg)\s+)?(?:\[(\d+)\s*:\s*0\]\s*)?m_axi_0_' + suffix + r'\b', text)
        if len(match) != 1:
            raise ValueError('Expected literal AXI ID declaration: ' + suffix)
        ids.append(int(match[0]) + 1 if match[0] else 1)
    if len(set(ids)) != 1 or ids[0] not in (1, 2):
        raise ValueError('Only consistent one/two-bit AXI IDs supported')
    if re.search(r'\bm_axi_[1-9]_', text):
        raise ValueError('Only single-port prepared kernels supported')
    expected = {'ap_clk': ('input', 1), 'ap_rst_n': ('input', 1)}
    expected.update({'s_axi_control_' + name: (direction, width) for name, direction, width in CONTROL})
    expected.update({'m_axi_0_' + name: (direction, signal_width(name, ident=ids[0]))
                     for name, (direction, _) in AXI.items()})
    parsed = {name: (direction, int(hi) + 1 if hi else 1) for direction, hi, name in re.findall(
        r'\b(input|output)\s+(?:(?:wire|logic|reg)\s+)?(?:\[(\d+)\s*:\s*0\]\s*)?(\w+)', text)}
    if any(parsed.get(name) != contract for name, contract in expected.items()):
        raise ValueError('Prepared kernel port contract differs from the supported AXI/AXI-Lite ABI')
    kinds = []
    for module, kind in [('memory_benchmark', 'memory_benchmark'), ('memory_probe', 'memory_probe_single')]:
        if re.search(r'\b' + module + r'\s+\w+\s*\(', text):
            kinds.append(kind)
    if len(kinds) != 1:
        raise ValueError('Cannot identify prepared kernel instance')
    sources = sorted(p for p in wrapper.parent.rglob('*') if p.suffix in ('.v', '.sv') and
                     not re.search(r'(^tb_|_tb\.|testbench)', p.name, re.I))
    headers = sorted(p for p in wrapper.parent.rglob('*') if p.suffix in ('.vh', '.svh'))
    if not all(any(p.name == name for p in sources) for name in ('control.sv', 'drain.sv')):
        raise ValueError('Prepared control.sv/drain.sv missing')
    return dict(kernel=kinds[0], axi_id_width=ids[0], sources=[str(p) for p in sources],
                headers=[str(p) for p in headers], wrapper=str(wrapper),
                rtl_sha256={str(p.relative_to(wrapper.parent)): digest(p) for p in sources + headers})


def signal_width(name, data=32, addr=64, ident=1, protocol='AXI4'):
    if name.endswith('addr'):
        return addr
    if name in ('awid', 'arid', 'rid', 'bid', 'wid'):
        return ident
    if name.endswith('len'):
        return 4 if protocol == 'AXI3' else 8
    if name in ('arlock', 'awlock'):
        return 2 if protocol == 'AXI3' else 1
    if name in ('wdata', 'rdata'):
        return data
    if name == 'wstrb':
        return data // 8
    return AXI[name][1]


def connection_list(port, bundle, names):
    return ',\n    '.join('.%s%s(%s.%s)' % (port, name, bundle, name) for name in names)


def harness_wiring(info):
    lines = []
    for name, direction, width in CONTROL:
        lines.append('%s %sctl_%s%s;' % ('reg' if direction == 'input' else 'wire',
                     '[%d:0] ' % (width - 1) if width > 1 else '', name, '=0' if direction == 'input' else ''))
    lines.append('fpga_kernel dut(.ap_clk(kernel_clk),.ap_rst_n(resetn),')
    lines.append(',\n'.join('.s_axi_control_%s(ctl_%s)' % (name, name) for name, _, _ in CONTROL) + ',')
    lines.append(connection_list('m_axi_0_', 'dut_axi', AXI) + ');')
    return '\n'.join(lines) + '\n'


def system_wiring(p, info, memory_clock='memory_clk', memory_reset='resetn', ready='ready'):
    ip = p['memory_ip']
    names = [name for name in AXI if name not in ('aruser', 'awuser', 'wuser', 'arregion', 'awregion')]
    lines = ['vcs_axi #(.ID_WIDTH(%d)) s_dut();' % info['axi_id_width'],
             'vcs_axi #(.ID_WIDTH(%d)) s_load();' % info['axi_id_width'],
             'vcs_axi #(.DATA_WIDTH(%d),.ADDR_WIDTH(%d),.ID_WIDTH(%d),.LEN_WIDTH(%d),.LOCK_WIDTH(%d)) m();' % (
                 ip['axi_data_width'], ip['axi_addr_width'], ip['axi_id_width'],
                 signal_width('arlen', protocol=ip['axi_protocol']), signal_width('arlock', protocol=ip['axi_protocol'])),
             'fpga_kernel_harness #(.AXI_ID_WIDTH(%d),.COMPILED_BENCHMARK(%d),.BASE_ADDR(64\'d%d),.GUARD_WORDS(%d)) harness(' % (
                 info['axi_id_width'], info['kernel'] == 'memory_benchmark', p['address_map']['kernel_base_addr'], p['address_map']['guard_words']),
             '.kernel_clk(kernel_clk),.resetn(resetn),.ready(%s),.dut_axi(s_dut),.load_axi(s_load));' % ready,
             'kernel_bridge_wrapper bridge(.kernel_clk(kernel_clk),.memory_clk(%s),.resetn(resetn),' % memory_clock]
    for label, bundle in [('S_DUT_', 's_dut'), ('S_LOAD_', 's_load'), ('M_MEM_', 'm')]:
        # SmartConnect handles slave IDs internally and emits an ID-less master.
        selected = [name for name in names if label != 'M_MEM_' or name not in ('arid', 'awid', 'rid', 'bid')]
        lines.append(connection_list(label, bundle, selected) + ',')
    lines[-1] = lines[-1].rstrip(',') + ');'
    lines += ["assign m.arid='0;", "assign m.awid='0;"]
    lines.append('always @(posedge kernel_clk) if(resetn) begin')
    for bundle in ('s_dut', 's_load'):
        for channel in ('aw', 'ar'):
            lines.append('if(%s.%svalid && |%s.%saddr[63:%d]) $fatal(1,"Address outside native aperture");' % (
                bundle, channel, bundle, channel, ip['axi_addr_width']))
    lines.append('end')
    return '\n'.join(lines)


def emit_backends(out, p, info):
    for name in ('axi_bus.sv', 'fpga_kernel_harness.sv'):
        shutil.copyfile(str(TEMPLATES / name), str(out / name))
    (out / 'kernel_wiring.svh').write_text(harness_wiring(info))
    ip = p['memory_ip']
    if ip['backend'] == 'hbm':
        connections = []
        names = [name for name in AXI if name not in ('aruser', 'awuser', 'wuser', 'arregion', 'awregion', 'arqos', 'awqos', 'arlock', 'awlock', 'arcache', 'awcache', 'arprot', 'awprot')]
        for name in names:
            expr = 'm.' + name
            if name in ('awaddr', 'araddr'):
                shift = ip['axi_size_code']
                expr = '{m.%s[%d:%d],%d\'b0}' % (name, ip['axi_addr_width'] - 1, shift, shift)
            elif name in ('awsize', 'arsize'):
                expr = "3'd%d" % ip['axi_size_code']
            connections.append('.AXI_00_%s(%s)' % (name.upper(), expr))
        connections += ['.AXI_00_WDATA_PARITY(write_parity)', '.AXI_00_ACLK(memory_clk)', '.AXI_00_ARESET_N(resetn)',
                        '.HBM_REF_CLK_0(ref_clk)', '.APB_0_PCLK(ref_clk)', '.APB_0_PRESET_N(resetn)',
                        '.APB_0_PADDR(22\'b0)', '.APB_0_PWDATA(32\'b0)', '.APB_0_PENABLE(1\'b0)',
                        '.APB_0_PSEL(1\'b0)', '.APB_0_PWRITE(1\'b0)', '.apb_complete_0(ready)']
        text = (TEMPLATES / 'tb_fpga_kernel_hbm.sv').read_text()
        replacements = dict(SYSTEM=system_wiring(p, info), IP_INSTANCE=ip['component_name'] + ' memory_ip(\n' + ',\n'.join(connections) + ');')
    else:
        names = [name for name in AXI if name not in ('aruser', 'awuser', 'wuser', 'arregion', 'awregion', 'arqos', 'awqos')]
        ports, assigns = [], []
        for name in names:
            direction = AXI[name][0]
            direction = 'output' if direction == 'output' else 'input'
            width = signal_width(name, ip['axi_data_width'], ip['axi_addr_width'], ip['axi_id_width'])
            ports.append('%s wire %sm_%s' % (direction, '[%d:0] ' % (width - 1) if width > 1 else '', name))
            expr = 'm.' + name
            if name in ('awaddr', 'araddr'):
                shift = ip['axi_size_code']
                expr = '{m.%s[%d:%d],%d\'b0}' % (name, ip['axi_addr_width'] - 1, shift, shift)
            elif name in ('awsize', 'arsize'):
                expr = "3'd%d" % ip['axi_size_code']
            assigns.append('assign %s=%s;' % ('m_' + name, expr) if direction == 'output' else 'assign m.%s=m_%s;' % (name, name))
        text = (TEMPLATES / 'ddr4_kernel_wrapper.sv').read_text()
        replacements = dict(PORTS=',\n'.join(ports), SYSTEM=system_wiring(p, info, ready='ready'), ASSIGNS='\n'.join(assigns))
    replacements.update(KERNEL_PERIOD_PS=p['clocks']['kernel_period_ps'], REF_PERIOD_PS=p['clocks']['ref_period_ps'],
                        MEMORY_PERIOD_PS=p['clocks']['memory_period_ps'] or 0, DATA_BYTES=ip['beat_align_bytes'])
    for key, value in replacements.items():
        text = text.replace('@@' + key + '@@', str(value))
    if re.search(r'@@\w+@@', text):
        raise ValueError('Unresolved backend template token')
    name = 'tb_fpga_kernel_hbm.sv' if ip['backend'] == 'hbm' else 'ddr4_kernel_wrapper.sv'
    (out / name).write_text(text)


def emit_tcl(p, info, out, simlib, ddr_xci=None):
    """Emit configuration data separately from the board-agnostic Tcl algorithm."""
    ip, sc = p['memory_ip'], p['smartconnect']
    variables = dict(out=out, libraries=simlib, part=p['part'], release=p['vivado_release'],
                     backend=ip['backend'], component=ip['component_name'], memory_vlnv=ip['vlnv'],
                     bridge_vlnv=sc['vlnv'], native_protocol=sc['master_protocol'],
                     native_width=sc['master_data_width'], native_addr=sc['master_addr_width'],
                     native_id=ip['axi_id_width'], slave_width=sc['slave_data_width'], slave_addr=sc['slave_addr_width'],
                     kernel_id=info['axi_id_width'], kernel_hz=int(p['clocks']['kernel_mhz'] * 1000000),
                     memory_hz=sc['memory_clock_hz'], ddr_xci=Path(ddr_xci).expanduser().resolve() if ddr_xci else '')
    lines = ['set %s %s' % (key, tcl(value)) for key, value in variables.items()]
    lines.append('set ip_config [list ' + ' '.join(tcl(v) for pair in ip['config'].items() for v in pair) + ']')
    lines.append((TEMPLATES / 'export_kernel.tcl').read_text())
    return '\n'.join(lines)


def matching_paren(text, start):
    depth = 0
    for pos in range(start, len(text)):
        if text[pos] == '(':
            depth += 1
        elif text[pos] == ')':
            depth -= 1
            if depth == 0:
                return pos
    raise ValueError('Unbalanced vendor instance')


def patch_ddr_example(text):
    """Replace exactly one vendor AXI TG; preserve the controller and DIMM nets."""
    clean = re.sub(r'/\*.*?\*/|//[^\n]*', lambda m: ' ' * len(m[0]), text, flags=re.S)
    matches = list(re.finditer(r'\bddr4_v2_2_\w*axi_tg_top\b', clean))
    if len(matches) != 1:
        raise ValueError('Expected exactly one DDR4 AXI traffic-generator instance')
    start = matches[0].start()
    pos = matches[0].end()
    while clean[pos].isspace():
        pos += 1
    if clean[pos] == '#':
        pos = matching_paren(clean, clean.index('(', pos)) + 1
    instance = re.match(r'\s*\w+\s*\(', clean[pos:])
    if not instance:
        raise ValueError('Unsupported DDR4 traffic-generator layout')
    opening = pos + instance.end() - 1
    closing = matching_paren(clean, opening)
    end = clean.find(';', closing) + 1
    if not end:
        raise ValueError('Unterminated DDR4 traffic generator')
    nets = {}
    for port, net in re.findall(r'\.(\w+)\s*\(\s*(\w+)\s*\)', clean[opening:closing]):
        match = re.fullmatch(r'c0_ddr4_s_axi_(\w+)', net, re.I)
        if match:
            suffix = match[1].lower()
            if suffix in nets and nets[suffix] != net:
                raise ValueError('Ambiguous DDR4 TG net: ' + suffix)
            nets[suffix] = net
    required = set(AXI) - {'awuser', 'aruser', 'wuser', 'awregion', 'arregion', 'awqos', 'arqos', 'awlock', 'arlock', 'awcache', 'arcache', 'awprot', 'arprot'}
    if not required <= set(nets):
        raise ValueError('Missing DDR4 AXI TG nets: ' + ','.join(sorted(required - set(nets))))
    clock = next((name for name in ('c0_ddr4_clk', 'c0_ddr4_ui_clk') if re.search(r'\b' + name + r'\b', clean)), None)
    for name in (clock, 'c0_ddr4_aresetn', 'c0_init_calib_complete'):
        if not name or not re.search(r'\b' + name + r'\b', clean):
            raise ValueError('Missing DDR4 clock/reset/calibration net')
    connections = ['.memory_clk(%s)' % clock, '.memory_resetn(c0_ddr4_aresetn)', '.ready(c0_init_calib_complete)']
    connections += ['.m_%s(%s)' % pair for pair in sorted(nets.items()) if pair[0] in AXI]
    replacement = 'ddr4_kernel_wrapper kernel_workload(\n' + ',\n'.join(connections) + ');'
    # The old TG's error output is now owned by the real workload checker.
    for port, net in re.findall(r'\.(\w+)\s*\(\s*(\w+)\s*\)', clean[opening:closing]):
        if port.lower() == 'compare_error':
            replacement += '\nassign %s=kernel_workload.harness.failed;' % net
    return text[:start] + replacement + text[end:]


def accelerate_ddr(text, simulation):
    name, value = simulation['parameter'], simulation['value']
    # Match either the example parameter declaration or its literal IP binding.
    pattern = r'(\bparameter\s+(?:string\s+)?' + re.escape(name) + r'\s*=\s*)"[^"]*"'
    patched, count = re.subn(pattern, lambda m: m[1] + '"' + value + '"', text)
    if not count:
        pattern = r'(\.' + re.escape(name) + r'\s*\(\s*)"[^"]*"'
        patched, count = re.subn(pattern, lambda m: m[1] + '"' + value + '"', text)
    if not count:
        raise ValueError('Official example lacks recognized ' + name + ' parameter; calibration not bypassed silently')
    return patched


def preserve_libraries(text, library_dir):
    """Modify private scripts only; retain vendor compile order and all sources."""
    text = re.sub(r'(?m)^([ \t]*)rm[ \t]+-rf[ \t]+["\']?\$\{?sim_lib_dir\}?["\']?[ \t]*;?[ \t]*$',
                  r'\1: # Shared private library tree retained', text)
    text, count = re.subn(r'(?m)^(\s*sim_lib_dir=).*$', lambda m: m[1] + shlex.quote(str(library_dir)), text)
    if count != 1:
        raise ValueError('Expected one vendor sim_lib_dir assignment')
    for phase in ('elaborate', 'simulate'):
        # Also neutralize calls carrying arguments inside run(), without relying
        # on the precise vendor launcher command line.
        text = re.sub(r'(?ms)^(\s*(?:function\s+)?' + phase +
                      r'\s*\(\)\s*\{)[^\n]*\n.*?^\s*\}',
                      lambda m: m[1] + '\n  : # compile-only export\n}', text)
        text = re.sub(r'(?m)^(\s*)' + phase + r'\s*;?\s*$', r'\1: # compile-only export', text)
    text = re.sub(r'(?m)^(\s*)(vlogan|vhdlan)\s+', r'\1\2 -full64 ', text)
    text = re.sub(r'(?m)^(\s*)vcs\s+', r'\1vcs -full64 -licqueue ', text)
    if re.search(r'(?m)^\s*rm\s+.*\$\{?sim_lib_dir', text):
        raise ValueError('Unrecognized vendor library cleanup')
    return text


def runtime_files(roots, out):
    records = {}
    for root in roots:
        for path in sorted(Path(root).rglob('*')):
            if path.suffix.lower() not in ('.mem', '.dat', '.hex', '.coe') or not path.is_file():
                continue
            sha = digest(path)
            if path.name in records and records[path.name]['sha256'] != sha:
                raise ValueError('Runtime file name collision: ' + path.name)
            records[path.name] = dict(sha256=sha, source=str(path))
            target = out / path.name
            if target.resolve() != path.resolve():
                shutil.copyfile(str(path), str(target))
    return records


def finalize_exports(out, p, info, simlib, vcs_bin=None):
    scripts = []
    for directory in ('ip_export', 'bridge_export'):
        candidates = list((out / directory).rglob('*.sh'))
        if len(candidates) != 1:
            raise ValueError('Expected one vendor launcher under ' + directory)
        source = candidates[0]
        private = source.with_name('compile-private.sh')
        private.write_text(preserve_libraries(source.read_text(), out / 'vcs_lib'))
        scripts.append(private)
    runtime = runtime_files([out / 'ip_project', out / 'example', out / 'ip_export', out / 'bridge_export'], out)
    # Merge after vendor scripts create their maps; use absolute paths everywhere.
    mapping = 'WORK > xil_defaultlib\nxil_defaultlib : ' + str(out / 'vcs_lib/xil_defaultlib') + '\nOTHERS=' + str(simlib / 'synopsys_sim.setup') + '\n'
    (out / 'synopsys_sim.setup').write_text(mapping)
    common = '#!/usr/bin/env bash\nset -euo pipefail\ncd "$(dirname "$0")"\nexport VCS_TARGET_ARCH="${VCS_TARGET_ARCH:-amd64}"\n'
    if vcs_bin:
        common += 'if [ -z "${VCS_HOME:-}" ]; then export VCS_HOME=%s; fi\n' % shlex.quote(str(Path(vcs_bin).expanduser().resolve().parent))
        common += 'export PATH=%s:"$PATH"\n' % shlex.quote(str(Path(vcs_bin).expanduser().resolve()))
    body = common
    for script in scripts:
        # Vivado setup() dispatches only on $1: noclean_files would skip mappings.
        # Shared-library cleanup is already disabled in the private script.
        # Propagate compiler failures through the vendor's vlogan/vhdlan | tee.
        body += '(cd %s && bash -e -o pipefail %s -lib_map_path %s)\n' % (
            shlex.quote(str(script.parent)), shlex.quote(script.name), shlex.quote(str(simlib)))
    # Merge maps via the same reusable exporter, not a generated ad-hoc Python script.
    body += shlex.quote(sys.executable) + ' ' + shlex.quote(str(Path(__file__).resolve())) + ' --merge-maps ' + shlex.quote(str(out)) + '\n'
    sources = [out / 'axi_bus.sv'] + [Path(path) for path in info['sources']] + [out / 'fpga_kernel_harness.sv']
    sources.append(out / ('tb_fpga_kernel_hbm.sv' if p['memory_ip']['backend'] == 'hbm' else 'ddr4_kernel_wrapper.sv'))
    includes = sorted({str(out)} | {str(Path(path).parent) for path in info['sources'] + info.get('headers', [])})
    body += 'vlogan -full64 -sverilog -work xil_defaultlib %s %s\n' % (
        ' '.join(shlex.quote('+incdir+' + path) for path in includes),
        ' '.join(shlex.quote(str(path)) for path in sources))
    (out / 'compile.sh').write_text(body)
    top = 'tb_fpga_kernel_hbm' if p['memory_ip']['backend'] == 'hbm' else 'sim_tb_top'
    (out / 'elaborate.sh').write_text(common + 'vcs -full64 -debug_acc -t ps -licqueue xil_defaultlib.' + top + ' xil_defaultlib.glbl -o simv\n')
    (out / 'simulate.sh').write_text(common + 'exec ./simv -no_save -licqueue "$@"\n')
    return runtime


def merge_maps(out):
    setup = out / 'synopsys_sim.setup'
    original = setup.read_text()
    mappings = {}
    for root in ('ip_export', 'bridge_export'):
        for path in (out / root).rglob('synopsys_sim.setup'):
            for line in path.read_text().splitlines():
                match = re.fullmatch(r'\s*(\w+)\s*:\s*(.+?)\s*', line)
                if match:
                    name, location = match.groups()
                    resolved = (path.parent / location).resolve()
                    if name in mappings and mappings[name] != resolved:
                        raise ValueError('Conflicting vendor library mapping: ' + name)
                    mappings[name] = resolved
    setup.write_text(original + ''.join('%s : %s\n' % pair for pair in sorted(mappings.items())))


def validate_ddr_xci(path, p):
    if p['memory_ip']['backend'] != 'ddr4':
        raise ValueError('--ddr-xci requires DDR4')
    path = Path(path).expanduser().resolve()
    raw = path.read_text()
    # XCI may be XML (2022.2) or JSON; Vivado checks the exact part and lock state.
    if raw.lstrip().startswith('{'):
        vlnv = json.loads(raw)['ip_inst']['component_reference']
    else:
        tree = ET.fromstring(raw)
        values = {node.tag.rsplit('}', 1)[-1]: node.text for node in tree if node.text}
        vlnv = ':'.join(values.get(key, '') for key in ('vendor', 'library', 'name', 'version'))
    if vlnv != p['memory_ip']['vlnv']:
        raise ValueError('DDR4 XCI IP identity mismatch')
    return path


def export_kernel(board, memory, prepared, simlib, vivado, vcs_bin, out, profile=None, ddr_xci=None, emit_only=False):
    p, profile_path = load_profile(board, memory, profile)
    out, simlib = Path(out).expanduser().resolve(), Path(simlib).expanduser().resolve()
    if out.exists():
        raise ValueError('Refusing to overwrite export directory')
    prepared_path = Path(prepared).expanduser().resolve()
    if simlib == out or simlib in out.parents or out in simlib.parents:
        raise ValueError('Export and shared simlib paths must not overlap')
    if prepared_path == out or prepared_path in out.parents or out in prepared_path.parents:
        raise ValueError('Export and prepared source paths must not overlap')
    if not (simlib / 'synopsys_sim.setup').is_file():
        raise ValueError('Missing simlib synopsys_sim.setup')
    if not emit_only:
        receipt = simlib / 'vivado-release.txt'
        if not receipt.is_file() or receipt.read_text().strip() != p['vivado_release']:
            raise ValueError('Vivado 2022.2 simlib release receipt required')
    if ddr_xci:
        ddr_xci = validate_ddr_xci(ddr_xci, p)
    # Validate directory inputs before writing output. Archives are extracted privately.
    archive = Path(prepared).expanduser().resolve().is_file()
    info = None if archive else inspect_prepared(prepared)
    out.mkdir(parents=True)
    if archive:
        info = inspect_prepared(unpack_prepared(prepared, out / 'prepared_archive'))
    copied = out / 'rtl'
    copied.mkdir()
    source_paths = []
    copied_headers = []
    for source in info['sources'] + info.get('headers', []):
        source = Path(source)
        target = copied / source.relative_to(Path(info['wrapper']).parent)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(source), str(target))
        (copied_headers if source.suffix in ('.vh', '.svh') else source_paths).append(str(target))
    info['sources'] = source_paths
    info['headers'] = copied_headers
    emit_backends(out, p, info)
    script = out / 'export_kernel.tcl'
    script.write_text(emit_tcl(p, info, out, simlib, ddr_xci))
    manifest = dict(profile_path=str(profile_path), profile_sha256=digest(profile_path), profile_id=p['profile_id'],
                    part=p['part'], memory_ip=p['memory_ip'], clocks=p['clocks'], address_map=p['address_map'],
                    kernel=info['kernel'], axi_id_width=info['axi_id_width'], rtl_sha256=info['rtl_sha256'],
                    status='source-emitted', runtime_files={}, vendor_execution_verified=False,
                    differences=['Standalone memory subsystem, not the Vitis shell; no platform latency equivalence claimed.'])
    manifest['exporter_sha256'] = digest(Path(__file__))
    manifest['template_sha256'] = {path.name: digest(path) for path in sorted(TEMPLATES.iterdir())
                                   if path.suffix in ('.sv', '.tcl', '.json')}
    if ddr_xci:
        manifest['ddr_xci'] = dict(path=str(ddr_xci), sha256=digest(ddr_xci))
    (out / 'export_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    if not emit_only:
        env = os.environ.copy()
        env['PATH'] = str(vcs_bin) + os.pathsep + env.get('PATH', '')
        env.setdefault('VCS_HOME', str(Path(vcs_bin).expanduser().resolve().parent))
        env.setdefault('VCS_TARGET_ARCH', 'amd64')
        identity = subprocess.check_output([vivado, '-version'], env=env, universal_newlines=True)
        if not re.search(r'Vivado\s+v?2022\.2\b', identity):
            raise ValueError('Vivado 2022.2 required')
        with (out / 'vivado-export.log').open('w') as log:
            subprocess.check_call([vivado, '-mode', 'batch', '-source', str(script)], cwd=str(out), env=env, stdout=log, stderr=subprocess.STDOUT)
        if p['memory_ip']['backend'] == 'ddr4':
            candidates = sorted({path.resolve() for directory in ('example', 'ip_export')
                                 for path in (out / directory).rglob('example_top.sv')})
            if not candidates:
                raise ValueError('Official DDR4 example_top.sv missing')
            manifest['ddr_examples'] = []
            for example in candidates:
                original = example.read_text()
                example.with_suffix('.sv.original').write_text(original)
                example.write_text(patch_ddr_example(original))
                manifest['ddr_examples'].append(dict(path=str(example.relative_to(out)),
                    original_sha256=hashlib.sha256(original.encode()).hexdigest(), patched_sha256=digest(example)))
            accelerated_files = []
            sv_sources = {path.resolve() for directory in ('example', 'ip_export')
                          for path in (out / directory).rglob('*.sv')}
            for source in sorted(sv_sources):
                content = source.read_text()
                if p['memory_ip']['simulation']['parameter'] not in content:
                    continue
                try:
                    accelerated = accelerate_ddr(content, p['memory_ip']['simulation'])
                except ValueError:
                    continue
                source.write_text(accelerated)
                accelerated_files.append(str(source.relative_to(out)))
            if not accelerated_files:
                raise ValueError('No recognized official DDR4 calibration parameter; see export log')
            manifest['ddr_calibration_parameter_files'] = accelerated_files
            for record in manifest['ddr_examples']:
                record['patched_sha256'] = digest(out / record['path'])
            if not list((out / 'example').rglob('ddr4_model.sv')):
                raise ValueError('Official DDR4 DIMM model missing from example project')
        manifest['runtime_files'] = finalize_exports(out, p, info, simlib, vcs_bin)
        manifest['status'] = 'exported-not-simulated'
        manifest['vivado_version'] = identity.strip()
        (out / 'export_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return manifest


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if len(argv) == 2 and argv[0] == '--merge-maps':
        merge_maps(Path(argv[1]))
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('board', 'memory', 'prepared', 'simlib', 'vivado', 'vcs-bin', 'out'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--profile')
    parser.add_argument('--ddr-xci')
    parser.add_argument('--emit-only', action='store_true', help='Offline generation only; does not claim a runnable vendor export')
    a = parser.parse_args(argv)
    try:
        export_kernel(a.board, a.memory, a.prepared, a.simlib, a.vivado, a.vcs_bin, a.out, a.profile, a.ddr_xci, a.emit_only)
    except (ValueError, OSError, KeyError, TypeError, ET.ParseError, subprocess.SubprocessError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
