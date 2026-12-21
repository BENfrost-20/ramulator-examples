"""Editorial tables; machine records retain full identifiers and numeric precision."""
import itertools
import re


def safe(value):
    return re.sub(r'[^A-Za-z0-9 ._+%()/#|-]', '', str(value))


def display(value, kind='number'):
    if value is None or value == '':
        return '—'
    if isinstance(value, (int, float)):
        if kind == 'time':
            return format(value, '.3f') if abs(value) < 1 else format(value, ',.2f')
        if kind == 'ratio':
            return format(value, ',.1f')
        return format(value, ',d') if isinstance(value, int) else format(value, ',.2f')
    return str(value)


def case_labels(rows):
    names = [r['case_name'] for r in rows if r.get('row_kind') != 'total']
    prefix = 'memory_benchmark_'
    shorten = bool(names) and all(name.startswith(prefix) for name in names)
    return lambda name: safe(name[len(prefix):] if shorten and name.startswith(prefix) else name)


def grouped(rows):
    ordered = sorted(rows, key=lambda r: (r['target'], r['comparison']))
    return [(key, list(items)) for key, items in itertools.groupby(ordered, key=lambda r: (r['target'], r['comparison']))]


def layout(rows, always_target=False):
    identities = sorted({(r['target'], r['comparison']) for r in rows})
    show_target = always_target or len({key[0] for key in identities}) > 1
    show_run = any(sum(key[0] == target for key in identities) > 1 for target, _ in identities)
    runs = {key: str(i + 1) for i, key in enumerate(identities)}
    columns = (['Target'] if show_target else []) + (['Run'] if show_run else [])
    def prefix(key):
        return ([safe(key[0])] if show_target else []) + ([runs[key]] if show_run else [])
    return columns, prefix, show_target


def table(stem, title, columns, formats, groups, text_columns, show_target):
    return dict(stem=stem, title=title, columns=columns, formats=formats, groups=groups,
                text_columns=text_columns, show_target=show_target, rows=[])


def add(table, key, values, total=False):
    table['rows'].append(dict(key=key, values=values, total=total))


def tables(name, rows, case_rows=()):
    if name == 'speedup':
        lead, prefix, show_target = layout(case_rows)
        count = len(lead) + 1
        cases = table('speedup_cases', 'Per-case execution time and speedup',
                      lead + ['Case', 'Ram', 'VCS', 'HW', 'VCS/Ram', 'HW/Ram', 'VCS/HW'],
                      ['text'] * count + ['time'] * 3 + ['ratio'] * 3,
                      [('Exec time (s)', 3), ('Speedup', 3)], count, show_target)
        label = case_labels(case_rows)
        keys = ('ram_exec_time_s', 'vcs_exec_time_s', 'hw_exec_time_s',
                'vcs_over_ram_exec', 'hw_over_ram_exec', 'vcs_over_hw_exec')
        for key, items in grouped(case_rows):
            for row in items:
                add(cases, key, prefix(key) + [label(row['case_name'])] + [row.get(k) for k in keys],
                    total=row.get('row_kind') == 'total')
        lead, prefix, show_target = layout(rows, always_target=True)
        setup = table('speedup_setup', 'One-time setup (s) and end-to-end speedup',
                      lead + ['Ram build', 'VCS comp+elab', 'VCS export', 'FPGA build', 'HW setup', 'VCS/Ram Tot', 'FPGA+HW/Ram Tot'],
                      ['text'] * len(lead) + ['time'] * 5 + ['ratio'] * 2,
                      [('One-time setup (s)', 5), ('End-to-end speedup', 2)], len(lead), show_target)
        keys = ('ramulator_build_time_s', 'vcs_build_time_s', 'vcs_export_time_s',
                'fpga_build_total_time_s', 'hw_host_build_time_s',
                'vcs_over_ramulator_total', 'fpga_plus_hw_over_ramulator_total')
        for key, items in grouped(rows):
            for row in items:
                values = prefix(key)
                if row.get('fpga_timing_source') == 'wall_seconds':
                    values[0] += ' (fallback)'
                add(setup, key, values + [row.get(k) for k in keys])
        return [cases, setup]

    from analysis.accuracy import statistics_for
    lead, prefix, show_target = layout(rows)
    count = len(lead) + 1
    cycles = table('accuracy_cycles', 'Core cycles & error (%)',
                   lead + ['Case', 'HW', 'Sim', 'VCS', 'Sim-HW %', 'VCS-HW %', 'Sim-VCS %'],
                   ['text'] * count + ['number'] * 6,
                   [('Core cycles', 3), ('Error (%)', 3)], count, show_target)
    traffic = table('accuracy_traffic', 'Traffic counters',
                    lead + ['Case', 'Source', 'AXI reads', 'AXI writes', 'DRAM reads', 'DRAM writes'],
                    ['text'] * (count + 1) + ['number'] * 4,
                    [('AXI', 2), ('DRAM', 2)], count + 1, show_target)
    label = case_labels(rows)
    pairs = ('sim_vs_hw', 'vcs_vs_hw', 'sim_vs_vcs')
    for key, items in grouped(rows):
        for row in items:
            add(cycles, key, prefix(key) + [label(row['case_name'])] +
                [row.get(k + '_cycles') for k in ('hw', 'sim', 'vcs')] +
                [row.get('signed_err_' + p + '_pct') for p in pairs])
            for source in ('hw', 'sim', 'vcs'):
                add(traffic, key, prefix(key) + [label(row['case_name']), 'Sim' if source == 'sim' else source.upper()] +
                    [row.get(source + '_' + k) for k in ('axi_reads', 'axi_writes', 'dram_reads', 'dram_writes')])
        stats = {p: statistics_for(items, p) for p in pairs}
        for title, field in (('Bias %', 'mean_bias_pct'), ('MAPE %', 'MAPE'),
                             ('Max |Err| %', 'max_abs_err_pct'), ('MAE', 'MAE'),
                             ('Coverage (MAE)', 'coverage_mae'), ('Coverage (%)', 'coverage_pct')):
            add(cycles, key, prefix(key) + [title, None, None, None] + [stats[p][field] for p in pairs], total=title == 'Bias %')
    return [cycles, traffic]


def tex_escape(value):
    escaped = {'\\': r'\textbackslash{}', '_': r'\_', '%': r'\%', '&': r'\&',
               '#': r'\#', '$': r'\$', '{': r'\{', '}': r'\}',
               '^': r'\textasciicircum{}', '~': r'\textasciitilde{}', '—': r'\textemdash{}'}
    return ''.join(escaped.get(c, c) for c in str(value))


def render(tables):
    """Return Markdown sections and one independently includable tabular per file."""
    md, files = [], {}
    for spec in tables:
        columns, text_columns = spec['columns'], spec['text_columns']
        md += ['### ' + spec['title'], '', '| ' + ' | '.join(columns) + ' |',
               '| ' + ' | '.join(['---'] * text_columns + ['---:'] * (len(columns) - text_columns)) + ' |']
        latex = [r'\begin{tabular}{' + 'l' * text_columns + 'r' * (len(columns) - text_columns) + '}', r'\toprule']
        headings = [''] * text_columns
        rules, start = [], text_columns + 1
        for heading, width in spec['groups']:
            headings.append(r'\multicolumn{' + str(width) + '}{c}{' + tex_escape(heading) + '}')
            rules.append(r'\cmidrule(lr){' + str(start) + '-' + str(start + width - 1) + '}')
            start += width
        latex += [' & '.join(headings) + r' \\', ' '.join(rules),
                  ' & '.join(tex_escape(c) for c in columns) + r' \\', r'\midrule']
        previous = None
        for row in spec['rows']:
            values, tex_values = [], []
            for value, kind in zip(row['values'], spec['formats']):
                formatted = display(value, kind)
                suffix = kind == 'ratio' and value is not None
                values.append(formatted + ('x' if suffix else ''))
                tex_values.append(tex_escape(formatted) + (r'$\times$' if suffix else ''))
            md.append('| ' + ' | '.join(v.replace('|', '\\|').replace('\n', ' ') for v in values) + ' |')
            if previous is not None and row['key'] != previous:
                latex.append(r'\addlinespace')
            if spec['show_target'] and previous is not None and row['key'][0] == previous[0]:
                tex_values[0] = ''
            if row['total']:
                latex.append(r'\midrule')
            latex.append(' & '.join(tex_values) + r' \\')
            previous = row['key']
        md.append('')
        latex += [r'\bottomrule', r'\end{tabular}']
        files[spec['stem']] = '\n'.join(latex) + '\n'
    return '\n'.join(md) + '\n', files
