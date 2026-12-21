"""Compare recorded core counters and separate AXI/DRAM traffic without alignment inference."""
import sys
from pathlib import Path

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import statistics
import json
from analysis.store import (Store, TRAFFIC, comparison_id, exclusion, groups, notes, number,
                            output, pairing_arguments, parser, provenance, report_inputs,
                            run, target, validate, warning, write_report)

PAIRS = ('sim_vs_hw', 'sim_vs_vcs', 'vcs_vs_hw')


def statistics_for(rows, pair):
    absolute = [r['abs_err_' + pair] for r in rows if r['abs_err_' + pair] is not None]
    relative = [r['rel_err_' + pair + '_pct'] for r in rows if r['rel_err_' + pair + '_pct'] is not None]
    signed = [r['signed_err_' + pair + '_pct'] for r in rows if r['signed_err_' + pair + '_pct'] is not None]
    return dict(count=len(relative), count_mae=len(absolute), count_pct=len(relative), total=len(rows),
                coverage_mae='%d/%d' % (len(absolute), len(rows)), coverage_pct='%d/%d' % (len(relative), len(rows)),
                MAE=statistics.mean(absolute) if absolute else None,
                MAPE=statistics.mean(relative) if relative else None,
                max_abs_err_pct=max(relative) if relative else None,
                mean_bias_pct=statistics.mean(signed) if signed else None)


def summary_for(rows, messages):
    summary = dict(report='accuracy', rows=len(rows), warnings=messages,
                   alignment='Raw core counters; alignment is not inferred.',
                   definitions={'signed_err_pct': '100 * (candidate - reference) / reference',
                                'MAE': 'All numerically valid pairs, including zero references.',
                                'MAPE': 'Absolute percentage error on nonzero references only.',
                                'traffic': 'AXI transactions and accepted DRAM requests are separate counters.'})
    for pair in PAIRS:
        summary[pair] = statistics_for(rows, pair)
    summary['comparisons'] = []
    identities = sorted({(r['target'], r['comparison']) for r in rows})
    for label, identity in identities:
        selected = [r for r in rows if r['target'] == label and r['comparison'] == identity]
        summary['comparisons'].append(dict(target=label, comparison=identity,
                                           statistics={p: statistics_for(selected, p) for p in PAIRS}))
    return summary


def analyze(store, args):
    rows, messages = [], []
    for group in groups(store, args):
        mismatches = validate(group, args, messages)
        names = set().union(*(set(r['cases']) for r in group if r))
        for record in group:
            if record:
                names.update(record['manifest'].get('selected_cases') or [])
        names = sorted(names)
        hw, sim, vcs = group
        for name in names:
            row = dict(target=target(group), comparison=comparison_id(group), case_name=name,
                       hw_run=hw.get('hw_run_id') if hw else None,
                       sim_run=sim.get('sim_run_id') if sim else None,
                       vcs_run=vcs.get('vendor_sim_id') if vcs else None,
                       validation_status='mismatch allowed' if mismatches else 'no explicit mismatch')
            for label, record in zip(('hw', 'sim', 'vcs'), group):
                case = record['cases'].get(name, {}) if record else {}
                reason = exclusion(record, case)
                if not reason and number(case.get('core_cycles')) is None:
                    reason = 'missing or invalid core cycles'
                row[label + '_status'] = 'excluded' if reason else 'included'
                row[label + '_exclusion'] = reason
                row[label + '_extra_json'] = json.dumps(case, sort_keys=True)
                if reason:
                    warning(messages, row['comparison'] + '/' + name + '/' + label + ': excluded: ' + reason)
                row[label + '_cycles'] = number(case.get('core_cycles')) if not reason else None
                for key in TRAFFIC:
                    row[label + '_' + key] = number(case.get(key)) if not exclusion(record, case) else None
            for pair in PAIRS:
                a, b = pair.split('_vs_')
                x, y = row[a + '_cycles'], row[b + '_cycles']
                delta = x - y if x is not None and y is not None else None
                signed = 100 * delta / y if delta is not None and y != 0 else None
                row['abs_err_' + pair] = abs(delta) if delta is not None else None
                row['signed_err_' + pair + '_pct'] = signed
                row['rel_err_' + pair + '_pct'] = abs(signed) if signed is not None else None
                row[pair + '_exclusion'] = ('missing/failed counter' if delta is None else
                                            'zero reference (percentage only)' if y == 0 else '')
            row.update(notes=notes(group) + '; Raw counters; alignment is not inferred.', provenance=provenance(group))
            rows.append(row)
    return rows, summary_for(rows, messages)


def main():
    p = parser(__doc__)
    pairing_arguments(p)
    args = p.parse_args()
    if args.reports:
        if any((args.hw_run, args.sim_run, args.vcs_run)):
            p.error('--reports cannot be combined with run selections')
        rows, messages, sources = report_inputs(args, 'accuracy')
        summary = summary_for(rows, messages)
        summary['source_reports'] = sources
    else:
        rows, summary = analyze(Store(args.store, args.board, args.memory), args)
    write_report(output(args), 'accuracy', rows, summary)


if __name__ == '__main__':
    run(main)
