"""Strict transport records and exact decimal rounding, matching PandA-bambu."""
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re
import xml.etree.ElementTree as ET

NAMES = ('read_forward', 'read_return', 'write_forward', 'write_return')
LIMIT = 2 ** 63 - 1


def number(text):
    if not isinstance(text, str) or len(text) > 10000 or not re.fullmatch(
            r'\+?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', text):
        raise ValueError('Expected finite non-negative decimal: ' + str(text))
    try:
        value = Decimal(text)
        if not value.is_finite() or value < 0 or abs(value.adjusted()) > 20000:
            raise ValueError('Time outside supported range')
        return value
    except InvalidOperation as exc:
        raise ValueError('Invalid decimal') from exc


def ceil_fraction(value):
    return (value.numerator + value.denominator - 1) // value.denominator


def clock_fs(ns):
    value = Fraction(number(str(ns))) * 1000000
    result = (2 * value.numerator + value.denominator) // (2 * value.denominator)
    if not 0 < result <= LIMIT:
        raise ValueError('Clock outside supported femtosecond range')
    return result


def parse_calibration(path, period_ns):
    text = path.read_text()
    if '<!DOCTYPE' in text or '<!ENTITY' in text:
        raise ValueError('DTD/entities are not calibration records')
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError('Invalid calibration XML: ' + str(exc)) from exc
    def attrs(node, required, optional=()):
        if node is None or not set(required) <= set(node.attrib) or set(node.attrib) - set(required) - set(optional):
            raise ValueError('Missing or unknown calibration attributes')
        if any(not value.strip() for value in node.attrib.values()):
            raise ValueError('Empty calibration attribute')
    attrs(root, ('schema_version','status','profile'))
    if root.tag != 'ramulator_configuration' or root.get('schema_version') != '1':
        raise ValueError('Expected ramulator_configuration schema_version=1')
    if root.get('status') not in ('draft','experimental','calibrated','not_validated'):
        raise ValueError('Unknown calibration status')
    for tag in ('identity','clocks_hz','delay_ns'):
        if len(root.findall(tag)) != 1:
            raise ValueError('Expected exactly one ' + tag)
    if any(n.tag not in ('identity','clocks_hz','delay_ns','provenance') for n in root):
        raise ValueError('Unsupported calibration element; no silently ignored corrections')
    identity = root.find('identity')
    attrs(identity, ('board_model','configuration_id'), ('fpga_speed_grade','dram_model','dram_speed_grade'))
    clocks = root.find('clocks_hz')
    attrs(clocks, ('accelerator','axi_frontend'), ('dram',))
    effective = clock_fs(period_ns)
    clock_values = {}
    for key, text in clocks.attrib.items():
        hz = Fraction(number(text))
        if hz <= 0:
            raise ValueError('Clock frequency must be positive')
        value = Fraction(10 ** 15, 1) / hz
        represented = (2 * value.numerator + value.denominator) // (2 * value.denominator)
        if key != 'dram' and represented != effective:
            raise ValueError('Calibration ' + key + ' clock differs from effective period_ns')
        clock_values[key] = represented
    delays = root.find('delay_ns')
    attrs(delays, NAMES)
    values = {key: ceil_fraction(Fraction(number(delays.get(key))) * 1000000) for key in NAMES}
    if any(value > LIMIT for value in values.values()):
        raise ValueError('Delay outside supported femtosecond range')
    return dict(calibration_identity=dict(identity.attrib, profile=root.get('profile'), status=root.get('status')),
                delay_ns={key: delays.get(key) for key in NAMES}, delay_fs=values,
                clocks_period_fs=clock_values,
                resolution='ceil(decimal_ns*1000000), then ceil(requested_fs/dram_period_fs) DRAM ticks')


def resolved_delays(record, dram_fs):
    if type(dram_fs) is not int or dram_fs <= 0:
        raise ValueError('Missing effective DRAM period')
    expected = record['clocks_period_fs'].get('dram')
    if expected is not None and abs(expected - dram_fs) >= 1000:
        raise ValueError('DRAM clock differs beyond picosecond precision')
    result = {}
    for key, value in record['delay_fs'].items():
        ticks = (value + dram_fs - 1) // dram_fs
        if ticks > 2 ** 31 - 1:
            raise ValueError('Transport exceeds integer TB range')
        result[key] = dict(requested_fs=value, dram_ticks=ticks, represented_fs=ticks * dram_fs)
    return result
