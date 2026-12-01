"""Vivado and Vitis release checks for the matched Alveo campaign."""

from pathlib import Path
import os
import re
import subprocess
import xml.etree.ElementTree as ET


AMD_RELEASE = '2022.2'


def matches_release(output, program):
    pattern = r'^\s*(?:\*+\s+)?' + re.escape(program) + r'\s+v?(\d{4}\.\d+(?:\.\d+)?)\b'
    versions = re.findall(pattern, output, re.IGNORECASE | re.MULTILINE)
    return bool(versions) and all(version == AMD_RELEASE for version in versions)


def require_tool(binary, program, flag, cwd=None):
    result = subprocess.run([binary, flag], cwd=cwd, capture_output=True,
                            text=True, errors='replace', timeout=30)
    output = result.stdout + result.stderr
    if result.returncode or not matches_release(output, program):
        raise ValueError(f'{program} {AMD_RELEASE} required: {binary}\n{output[-2000:]}')
    return output


def require_link_vivado(binary, cwd=None, check_binary=True):
    if check_binary:
        require_tool(binary, 'Vivado', '-version', cwd)
    root = os.environ.get('XILINX_VIVADO')
    if root:
        selected = Path(root) / 'bin/vivado'
        if selected.resolve() != Path(binary).resolve():
            require_tool(selected, 'Vivado', '-version', cwd)


def require_xo_release(archive):
    versions = set()
    for name in archive.namelist():
        if Path(name).name == 'component.xml':
            root = ET.fromstring(archive.read(name))
            versions.update((node.text or '').strip() for node in root.iter()
                            if node.tag.rsplit('}', 1)[-1] == 'xilinxVersion')
    if versions != {AMD_RELEASE}:
        found = ', '.join(sorted(versions)) or 'missing'
        raise ValueError(f'XO must have Vivado {AMD_RELEASE} component metadata (found {found})')
