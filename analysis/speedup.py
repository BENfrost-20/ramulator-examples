"""Compare recorded workflow timings; absent phases remain null."""
from analysis.store import (Store, groups, notes, number, output, pairing_arguments,
                            parser, provenance, ratio, run, write_report)


def analyze(store, args):
    rows = []
    for hw, sim, vcs in groups(store, args):
        build_id = (hw or {}).get('build_id')
        build = store.records['builds'].get(build_id)
        group = (hw, sim, vcs, build)
        row = dict(hw_run=(hw or {}).get('hw_run_id'), sim_run=(sim or {}).get('sim_run_id'),
                   vcs_run=(vcs or {}).get('vendor_sim_id'), build_id=build_id)
        for prefix, record, fields in [
                ('ramulator', sim, 'total_time_s build_time_s exec_time_s jobs'),
                ('vcs', vcs, 'total_time_s compile_time_s elab_time_s sim_time_s exec_time_s jobs'),
                ('fpga_build', build, 'total_time_s hls_time_s impl_time_s jobs'),
                ('hw', hw, 'total_time_s exec_time_s')]:
            timing = record['manifest'].get('timing', {}) if record else {}
            for field in fields.split():
                row[prefix + '_' + field] = number(timing.get(field))
        for name, numerator, denominator in [
                ('vcs_over_ramulator_total', 'vcs_total_time_s', 'ramulator_total_time_s'),
                ('vcs_over_ramulator_exec', 'vcs_exec_time_s', 'ramulator_exec_time_s'),
                ('fpga_build_over_ramulator_total', 'fpga_build_total_time_s', 'ramulator_total_time_s'),
                ('hw_over_ramulator_exec', 'hw_exec_time_s', 'ramulator_exec_time_s')]:
            row[name] = ratio(row[numerator], row[denominator])
        build_total, hw_total = row['fpga_build_total_time_s'], row['hw_total_time_s']
        row['fpga_plus_hw_total_time_s'] = build_total + hw_total if build_total is not None and hw_total is not None else None
        row['fpga_plus_hw_over_ramulator_total'] = ratio(row['fpga_plus_hw_total_time_s'], row['ramulator_total_time_s'])
        row.update(notes=notes(group) + '; Missing phases are unmeasured, not zero.', provenance=provenance(group))
        rows.append(row)
    return rows, {'rows': len(rows), 'missing': 'Unmeasured phases are null; no phase timing is inferred.'}


def main():
    p = parser(__doc__)
    pairing_arguments(p)
    p.add_argument('--plot', action='store_true')
    args = p.parse_args()
    out = output(args)
    rows, summary = analyze(Store(args.store, args.board, args.memory), args)
    if args.plot:
        try:
            import matplotlib.pyplot as plt
        except ImportError:
            summary['plot_note'] = 'Plot skipped: matplotlib is unavailable.'
            print(summary['plot_note'])
        else:
            values = [(str(i), r['vcs_over_ramulator_total']) for i, r in enumerate(rows) if r['vcs_over_ramulator_total'] is not None]
            fig, ax = plt.subplots()
            ax.bar([v[0] for v in values], [v[1] for v in values])
            ax.set(xlabel='Report row', ylabel='VCS / Ramulator total wall time')
            for ext in ('png', 'pdf'):
                fig.savefig(str(out / ('speedup.' + ext)), bbox_inches='tight')
            plt.close(fig)
    write_report(out, 'speedup', rows, summary)


if __name__ == '__main__':
    run(main)
