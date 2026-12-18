"""Compare explicitly linked cycle counters and traffic, without alignment inference."""
import json
import statistics
from analysis.store import (Store, groups, notes, number, output, pairing_arguments,
                            parser, provenance, ratio, run, write_report)


def analyze(store, args):
    rows = []
    for group in groups(store, args):
        names = sorted(set().union(*(set(r['cases']) for r in group if r)))
        hw, sim, vcs = group
        for name in names:
            row = {'case_name': name, 'hw_run': hw.get('hw_run_id') if hw else None,
                   'sim_run': sim.get('sim_run_id') if sim else None,
                   'vcs_run': vcs.get('vendor_sim_id') if vcs else None}
            caveats = [notes(group), 'Counters compared as recorded; alignment is not inferred.']
            for label, record in [('hw', hw), ('sim', sim), ('vcs', vcs)]:
                case = record['cases'].get(name, {}) if record else {}
                valid = str(case.get('status', case.get('functional_status', 'pass'))).lower() in ('pass', 'passed', 'ok', 'complete')
                for target, source in [('cycles', 'core_cycles'), ('dram_reads', 'dram_reads'), ('dram_writes', 'dram_writes')]:
                    row[label + '_' + target] = number(case.get(source)) if valid else None
                if case.get('extra_json'):
                    caveats.append(label + ': ' + json.dumps(case['extra_json'], sort_keys=True))
                if not case:
                    caveats.append(label + ': missing case/run')
            for a, b in [('sim', 'hw'), ('sim', 'vcs'), ('vcs', 'hw')]:
                x, y = row[a + '_cycles'], row[b + '_cycles']
                err = abs(x - y) if x is not None and y is not None else None
                row['abs_err_' + a + '_vs_' + b] = err
                rel = ratio(err, y)
                row['rel_err_' + a + '_vs_' + b + '_pct'] = rel * 100 if rel is not None else None
            row.update(notes='; '.join(caveats), provenance=provenance(group))
            rows.append(row)
    summary = {'rows': len(rows), 'alignment': 'Raw counters only; consult notes before interpreting errors.'}
    for pair in ('sim_vs_hw', 'sim_vs_vcs', 'vcs_vs_hw'):
        valid = [r for r in rows if r['rel_err_' + pair + '_pct'] is not None]
        rels = [r['rel_err_' + pair + '_pct'] for r in valid]
        summary[pair] = dict(count=len(valid), MAE=statistics.mean(r['abs_err_' + pair] for r in valid) if valid else None,
                             MAPE=statistics.mean(rels) if rels else None, max_abs_err_pct=max(rels) if rels else None)
    return rows, summary


def main():
    p = parser(__doc__)
    pairing_arguments(p)
    args = p.parse_args()
    out = output(args)
    rows, summary = analyze(Store(args.store, args.board, args.memory), args)
    write_report(out, 'accuracy', rows, summary)


if __name__ == '__main__':
    run(main)
