"""Compare recorded workflow timings and produce compact tables, without plots."""
import sys
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analysis.store import (Store, comparison_id, exclusion, groups, notes, number,
                            output, pairing_arguments, parser, provenance, ratio,
                            report_inputs, run, target, timing, validate, warning, write_report)


def build_timing(record, fallback, messages):
    values = timing(record)
    manifest = record['manifest'] if record else {}
    source = 'timing'
    if manifest.get('promoted_from_scratch'):
        phases = values.get('phases_s') or {}
        legacy = (not manifest.get('promotion_timing') and
                  number(values.get('hls_time_s')) in (None, 0) and
                  number(values.get('impl_time_s')) in (None, 0) and
                  not any(number(phases.get(k)) for k in ('hls_s', 'prepare_s', 'package_s', 'link_s')))
        if legacy:
            values = {}
            warning(messages, str(record.get('build_id')) + ': legacy promotion timing is not build timing')
        if number(values.get('total_time_s')) is None:
            source = 'unmeasured'
            if fallback:
                wall = manifest.get('wall_seconds') or {}
                parts = [number(wall.get(k)) for k in ('generate', 'prepare', 'package', 'link')]
                if all(v is not None for v in parts):
                    values = dict(total_time_s=sum(parts), hls_time_s=sum(parts[:3]), impl_time_s=parts[3])
                    source = 'wall_seconds'
                    warning(messages, str(record.get('build_id')) + ': using wall_seconds fallback (phase sum, not end-to-end wall time)')
            if source == 'unmeasured':
                warning(messages, str(record.get('build_id')) + ': original FPGA build timing is unmeasured')
    return values, source


def summary_for(rows, messages, case_rows=None):
    return dict(report='speedup', rows=len(rows), warnings=messages, case_records=case_rows or [],
                wall_seconds_fallback=any(r.get('fpga_timing_source') == 'wall_seconds' for r in rows),
                missing='Unmeasured phases are null; no phase timing is inferred without explicit fallback.',
                definitions={'ratios': 'Numerator / Ramulator time; >1 means Ramulator takes less wall time.',
                             'hw_exec': 'Recorded per-case host wall time, not kernel-only time.',
                             'case_total': 'Sum of cases with valid execution times in all three sources; ratios of sums.',
                             'fpga_build_hls': 'Generation + preparation + packaging.'})


def case_ratios(row):
    for key, a, b in (('vcs_over_ram_exec', 'vcs', 'ram'),
                      ('hw_over_ram_exec', 'hw', 'ram'),
                      ('vcs_over_hw_exec', 'vcs', 'hw')):
        x, y = row[a + '_exec_time_s'], row[b + '_exec_time_s']
        row[key] = ratio(x, y)
        row[key + '_exclusion'] = ('missing/failed execution time' if x is None or y is None else
                                   'zero denominator' if y == 0 else '')


def analyze_cases(group, validation_status, messages):
    """Use recorded case timings only; never distribute run totals over cases."""
    names = set().union(*(set(r['cases']) for r in group if r))
    for record in group:
        if record:
            names.update(record['manifest'].get('selected_cases') or [])
    rows = []
    identity = dict(target=target(group), comparison=comparison_id(group),
                    hw_run=(group[0] or {}).get('hw_run_id'),
                    sim_run=(group[1] or {}).get('sim_run_id'),
                    vcs_run=(group[2] or {}).get('vendor_sim_id'),
                    validation_status=validation_status, provenance=provenance(group))
    for name in sorted(names):
        row = dict(identity, case_name=name, row_kind='case')
        for label, record in zip(('hw', 'ram', 'vcs'), group):
            case = record['cases'].get(name, {}) if record else {}
            reason = exclusion(record, case)
            elapsed = number(case.get('exec_time_s'))
            if not reason and elapsed is None:
                reason = 'missing or invalid per-case exec_time_s'
            row[label + '_exec_time_s'] = elapsed if not reason else None
            row[label + '_status'] = 'excluded' if reason else 'included'
            row[label + '_exclusion'] = reason
            if reason:
                warning(messages, row['comparison'] + '/' + name + '/' + label + ': ' + reason)
        row['common_valid'] = all(row[k + '_exec_time_s'] is not None for k in ('ram', 'vcs', 'hw'))
        case_ratios(row)
        rows.append(row)
    common = [r for r in rows if r['common_valid']]
    total = dict(identity, case_name='Total', row_kind='total', common_valid=bool(common))
    for label in ('ram', 'vcs', 'hw'):
        total[label + '_exec_time_s'] = sum(r[label + '_exec_time_s'] for r in common) if common else None
        total[label + '_status'] = 'included' if common else 'excluded'
        total[label + '_exclusion'] = '' if common else 'no common valid cases'
    case_ratios(total)
    for row in rows + [total]:
        row.update(common_cases=len(common), total_cases=len(rows),
                   notes='Total uses common valid cases only. HW time includes host overhead; not kernel-only.')
    return rows + [total]


def analyze(store, args):
    rows, messages, case_rows = [], [], []
    for hw, sim, vcs in groups(store, args):
        compared = (hw, sim, vcs)
        mismatches = validate(compared, args, messages)
        build_id = (hw or {}).get('build_id')
        build = store.records['builds'].get(build_id)
        group = compared + (build,)
        row = dict(target=target(compared), comparison=comparison_id(compared),
                   hw_run=(hw or {}).get('hw_run_id'), sim_run=(sim or {}).get('sim_run_id'),
                   vcs_run=(vcs or {}).get('vendor_sim_id'), build_id=build_id,
                   validation_status='mismatch allowed' if mismatches else 'no explicit mismatch')
        for prefix, record, fields in [
                ('ramulator', sim, 'total_time_s build_time_s exec_time_s jobs'),
                ('vcs', vcs, 'total_time_s export_time_s compile_time_s elab_time_s build_time_s sim_time_s exec_time_s jobs'),
                ('fpga_build', build, 'total_time_s hls_time_s impl_time_s jobs'),
                ('hw', hw, 'total_time_s host_build_time_s program_time_s exec_time_s')]:
            values = timing(record)
            if prefix == 'fpga_build':
                values, row['fpga_timing_source'] = build_timing(record, getattr(args, 'use_wall_seconds_fallback', False), messages)
            reason = exclusion(record)
            if not reason and record and prefix in ('ramulator', 'vcs', 'hw'):
                if any(exclusion(record, c) for c in record['cases'].values()):
                    reason = 'workflow contains failed cases'
            if not reason and not any(number(values.get(k)) is not None for k in ('total_time_s', 'exec_time_s')):
                reason = 'unmeasured timing'
            if reason:
                warning(messages, prefix + ': excluded timing: ' + reason)
            row[prefix + '_status'] = 'excluded' if reason else 'included'
            row[prefix + '_exclusion'] = reason
            for field in fields.split():
                row[prefix + '_' + field] = number(values.get(field)) if not reason else None
        if row['vcs_build_time_s'] is None:
            parts = (row['vcs_compile_time_s'], row['vcs_elab_time_s'])
            if all(p is not None for p in parts):
                row['vcs_build_time_s'] = sum(parts)
        for name, numerator, denominator in [
                ('vcs_over_ramulator_total', 'vcs_total_time_s', 'ramulator_total_time_s'),
                ('vcs_over_ramulator_exec', 'vcs_exec_time_s', 'ramulator_exec_time_s'),
                ('fpga_build_over_ramulator_total', 'fpga_build_total_time_s', 'ramulator_total_time_s'),
                ('hw_over_ramulator_exec', 'hw_exec_time_s', 'ramulator_exec_time_s')]:
            row[name] = ratio(row[numerator], row[denominator])
        build_total, hw_total = row['fpga_build_total_time_s'], row['hw_total_time_s']
        row['fpga_plus_hw_total_time_s'] = build_total + hw_total if build_total is not None and hw_total is not None else None
        row['fpga_plus_hw_over_ramulator_total'] = ratio(row['fpga_plus_hw_total_time_s'], row['ramulator_total_time_s'])
        row.update(notes=notes(group) + '; FPGA timing source: ' + row['fpga_timing_source'], provenance=provenance(group))
        rows.append(row)
        case_rows.extend(analyze_cases(compared, row['validation_status'], messages))
    return rows, summary_for(rows, messages, case_rows)


def main():
    p = parser(__doc__)
    pairing_arguments(p)
    p.add_argument('--use-wall-seconds-fallback', action='store_true')
    args = p.parse_args()
    if args.reports:
        if any((args.hw_run, args.sim_run, args.vcs_run)):
            p.error('--reports cannot be combined with run selections')
        rows, messages, sources, case_rows = report_inputs(args, 'speedup', include_cases=True)
        summary = summary_for(rows, messages, case_rows)
        summary['source_reports'] = sources
    else:
        rows, summary = analyze(Store(args.store, args.board, args.memory), args)
    write_report(output(args), 'speedup', rows, summary)


if __name__ == '__main__':
    run(main)
