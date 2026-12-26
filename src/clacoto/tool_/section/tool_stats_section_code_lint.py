"""Definition and collection of the code_lint report section.

Search: code_lint stats section definition and collection.
Documentation: tool_stats_sections
"""
from clacoto.tool_.section.tool_stats_section import StatsRun, _TILE_PLACE
from clacoto.tool_.tool_stats_lint import tool_stats_lint_collect


def tool_stats_section_code_lint_define(show_queries: bool) -> dict:
    """Return the code_lint section definition.

    Search: code_lint stats section definition, code_lint report widgets.
    """
    # The lint-debt trail lives in its own "Core" group (guard-rail redesign, owner 21.12):
    # debt is a STATE, not a daily rate — every day carries each repo's last measurement
    # (`tool_stats_lint._lint_debt_carry`), so a quiet day reads flat, never as a −62 %
    # victory (data bug 2 of the guard-rail review).
    return {'id': 'code_lint', 'title': 'Code lint', 'group': 'Core', 'order': 7,
     'description': 'Lint debt over time, per rule and per repo',
     'no_area_titles': True,
     'loop': {'steps': [{'n': '7', 'label': 'A card builds it'}],
              'parts': [{'label': 'tool pattern', 'kind': 'core'},
                        {'label': 'layer rules', 'kind': 'core'},
                        {'label': 'deploy precheck lint lane', 'kind': 'layer'}]},
     'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['debt_day'],
                'below': ['payoff', 'rule_bars', 'stop_look', 'top_files', 'repos_table',
                          'lint_notes']},
     'widgets': [
        {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
         'place': {'h': 2, 'fit': True}},
        {'type': 'kpi', 'id': 'debt_now', 'label': 'Lint debt now', 'place': _TILE_PLACE,
         'agg': 'last', 'metric': 'lint_debt_total', 'invert': True,
         'delta_from': 'window_start', 'anchor': 'payoff'},
        {'type': 'kpi', 'id': 'lint_stop', 'label': 'New-code findings (STOP)',
         'place': _TILE_PLACE, 'planned': True,
         'note': 'the precheck gate counts only the --full LOOK sweep today; the STOP count '
                 'of changed code is not journaled (implementation: the lint lane of the '
                 'deploy precheck)'},
        {'type': 'kpi', 'id': 'biggest_rule', 'label': 'Biggest rule', 'place': _TILE_PLACE,
         'agg': 'top_share', 'items': 'lint_debt', 'split': '|', 'anchor': 'rule_bars',
         'tip': 'the rule holding the largest share of the current debt, last value per key'},
        {'type': 'kpi', 'id': 'debt_fresh', 'label': 'Repos measured in 24 h',
         'place': _TILE_PLACE, 'calc': 'fresh_repos', 'items': 'lint_debt', 'within_h': 24,
         'anchor': 'repos_table'},
        {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
         'place': {'h': 10, 'fit': True}, 'info': 'worst first · a line opens its block',
         'clear': 'All clear',
         'rules': [
            {'id': 'stale', 'tile': 'debt_fresh', 'page': 'code_lint',
             'short': 'a repo not measured', 'check': 'stale', 'items': 'lint_debt',
             'amber_days': 1, 'red_days': 7,
             'text': '{name} carries a lint snapshot {t} days old',
             'clear': 'every repo in the sum was measured in the last day'},
            {'id': 'stop', 'page': 'code_lint', 'short': 'new-code findings hidden',
             'check': 'missing_metric', 'metric': 'lint_stop',
             'text': 'new-code (STOP) findings are not journaled — the page cannot promise '
                     'clean changed code, only the LOOK sweep of whole repos',
             'clear': 'STOP findings ride the journal'},
            {'id': 'debt', 'tile': 'debt_now', 'page': 'code_lint', 'short': 'lint debt',
             'check': 'debt_grew', 'metric': 'lint_debt_total',
             'delta_from': 'window_start',
             'text': 'lint debt grew {t} since {day} (now {d})',
             'clear': 'lint debt {d}, {t} since {day}'},
]},
        # Debt as a state: one carried stack bar per day split by repo — the height is the
        # debt that EXISTS, a quiet day keeps its slice at the last measured height.
        {'type': 'timeseries', 'id': 'debt_day', 'title': 'Lint debt per day by repo',
         'info': 'carried forward — a repo not measured again keeps its last height',
         'style': 'stack', 'empty': True,
         'series_by': {'metric': 'lint_debt_total', 'top': 5, 'rest': 'other repos'},
         'sum_note': 'debt summed over days (area), not the current debt',
         'totals': [{'label': 'Debt now', 'metric': 'lint_debt_total', 'agg': 'last',
                     'delta': 'abs'}]},
        # Who pays it off: each repo's line starts at 0 on its first measurement day; a flat
        # line is a repo nobody linted again — the same honesty as the stack above.
        {'type': 'timeseries', 'id': 'payoff',
         'title': "Who pays it off · change since each repo's first measurement",
         'info': '0 is the first measurement · flat means not measured again', 'style': 'line',
         'series_by': {'metric': 'lint_debt_total', 'top': 8}, 'delta_from_first': True,
         'refs': [{'y': 0, 'label': 'first measurement'}]},
        {'type': 'bar', 'id': 'rule_bars', 'title': 'The debt by rule · last snapshot',
         'items': 'lint_debt', 'split': '|', 'last': True, 'top': 12,
         'note': 'keys are `rule|repo`; the bar sums the last value of every repo of the rule'},
        {'type': 'planned', 'id': 'stop_look', 'title': 'STOP vs LOOK, run by run',
         'hidden': True,
         'text': 'The gate counts only the --full LOOK sweep today, so the page cannot show '
                 'what a run blocked outright. Implementation: the lint lane of the deploy '
                 'precheck journals its STOP count beside the LOOK count per run.',
         'from': 'deploy'},
        {'type': 'planned', 'id': 'top_files', 'title': 'Where the debt sits, file by file',
         'hidden': True,
         'text': 'The journal stores one count per rule per repo — no file paths, so a '
                 'hot-file list would be an invention. Implementation: the lint collector '
                 'keeps a top-file tail beside the per-rule counts.',
         'from': 'code_lint'},
        {'type': 'table', 'id': 'repos_table', 'title': 'Repos', 'items': 'projects',
         'source': 'code_lint', 'groups': True,
         'info': 'debt carried from each repo’s last run · spark is debt per day',
         'columns': [{'label': 'Repo', 'key': 'key', 'status': True},
                     {'label': 'Debt', 'key': 'lint_debt_total', 'source': 'code_lint',
                      'agg': 'last', 'delta': True, 'better': 'down'},
                     {'label': 'Since first measured', 'source': 'code_lint',
                      'key': 'lint_debt_total', 'delta_from': 'window_start',
                      'better': 'down'},
                     {'label': 'Last measured', 'last_seen_of': 'lint_debt'},
                     {'label': 'Debt per day', 'spark': 'lint_debt_total'}]},
        {'type': 'list', 'id': 'lint_notes', 'title': 'How to read this', 'lines': [
            'Debt is a state: an integrate run records lint only for the repos it touched, '
            'so every day carries each repo’s LAST measurement forward (since 20.12, the '
            'data bug of the guard-rail review). A repo whose snapshot is older than a day '
            'is flagged stale instead of silently dropped from the sum.',
            'The table column pairs this way: Debt = current snapshot, Since first measured = '
            'who pays off (negative means a real payoff), Last measured = the snapshot’s age.',
            'LOOK debt counts whole repos; STOP findings (changed code only, blocking in the '
            'gate) are not journaled yet — until they are, the page never claims "clean new '
            'code", only "no growth in what we can see".',
            'Rules with a zero at the window’s end are hidden; the bar top-12 hides the '
            'long tail, the table never silently dropped a nonzero rule.']},
    ]}


def tool_stats_section_code_lint_collect(run: StatsRun) -> None:
    """Collect the code_lint section's data and items into the run.

    Search: collect code_lint stats section, code_lint report buckets.
    """
    if run.hourly:
        tool_stats_lint_collect(run.journal, run.data['code_lint'],
                                run.items['code_lint'], bucket_key=run.bucket_key)
        return
    tool_stats_lint_collect(run.journal, run.data['code_lint'],
                            run.items['code_lint'], now=run.now)

    def _finish(sections, project_keys, day_list):
        section = next((s for s in sections if s.get('id') == 'code_lint'), None)
        if section is None or not section.get('data_first'):
            return
        notes = next((w for w in section.get('widgets') or []
                      if w.get('id') == 'lint_notes'), None)
        if notes is not None:
            line = (f"First lint measurement: {section['data_first']} — debt and its rule "
                    'bars read the latest whole snapshot of every repo, and a rule retired '
                    'by that snapshot carries a zero at its timestamp.')
            lines = notes.setdefault('lines', [])
            if line not in lines:
                lines.append(line)

    run.finishers.append(_finish)
