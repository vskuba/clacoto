"""Definition and collection of the overview report section.

Search: overview stats section definition and collection.
Documentation: stats_section
"""
from clacoto.tool_.section_.tool_stats_section import StatsRun, _TILE_PLACE
from clacoto.tool_.section_.tool_stats_section import (TOOL_STATS_ORIGIN_LABELS,
                                                         TOOL_STATS_TOOL_FAIL_RULES)


def tool_stats_overview_section_define(show_queries: bool) -> dict:
    """Return the overview section definition.

    Search: overview stats section definition, overview report widgets.
    """

    return {'id': 'overview', 'title': 'Overview', 'group': 'General', 'order': 1,
     'description': 'Verdict, health tiles, flags, the daily load, projects',
     # The redesign (owner 20.12): the page answers four questions in order — anything red?
     # (the verdict line, built from the flags); healthy vs the previous window? (the six
     # health tiles, each the link to its page); where must I act? (the flags feed, worst
     # first); which projects carry the load? (the table). The old 19-KPI list, the runs bar
     # and the attribution prose are gone (About owns the prose now), and the extension KPI
     # fold stopped: every other number stays on its own page.
     'no_area_titles': True,   # the card titles say what the blocks answer (no CHARTS/DETAIL)
     'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['activity'],
                'below': ['proj_table']},
     'widgets': [
        # The verdict line (block 1, f7): the renderer derives it from the flags evaluation —
        # "N areas need you", the red/amber/clear pills and a sentence built from the red
        # rules' titles. It sits above the tiles, full width, and the same evaluation dots
        # the sidebar links, so the state reads from every page.
        {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
         'place': {'h': 2, 'fit': True}},
        # (f)3 — SIX health KPIs (§b block 2). Each tile links to its `page`, shows its
        # value and its change against the previous window, and "no baseline
        # (data from <meta.data_first>)" when the source journal has no previous window (f)4.
        # `spark` names a per-day ratio
        # (num/den over the tile's own source) the tile draws as a tiny bar row; `sub` names
        # extra metrics for the sub line ("of 154 searches · 17 weak").
        {'type': 'kpi', 'id': 'integrate_ok', 'label': 'Integrate runs OK', 'place': _TILE_PLACE,
         'num': 'ok_runs', 'den': 'runs', 'format': 'pct', 'source': 'deploy',
         'page': 'deploy', 'page_label': 'Deploy / integrate',
         },
        {'type': 'kpi', 'id': 'denies_converted', 'label': 'Denies → search',
         'place': _TILE_PLACE, 'num': 'converted', 'den': 'denies', 'format': 'pct', 'source': 'hooks',
         'invert': True, 'page': 'hooks', 'page_label': 'Hooks',
         },
        {'type': 'kpi', 'id': 'tests_full_ok', 'label': 'Full test runs OK',
         'place': _TILE_PLACE, 'num': 'full_pass', 'den': 'runs_full', 'format': 'pct', 'source': 'clacoto',
         'page': 'clacoto', 'page_label': 'Tests'},
        {'type': 'kpi', 'id': 'tool_fails', 'label': 'Tool runs failing',
         'place': _TILE_PLACE, 'num': 'failures', 'den': 'runs', 'format': 'pct', 'invert': True,
         'spark': {'num': 'failures', 'den': 'runs'},
         'page': 'tools', 'page_label': 'Tools'},
        # Item 7 (model 34): the tile is the TRUE zero-hit count (4 of 963), not the miss
        # registry's 25 events; the registry has its own Search tile and the miss flags.
        {'type': 'kpi', 'id': 'not_found', 'label': 'Zero-hit searches', 'place': _TILE_PLACE,
         'metric': 'zero',
         'source': 'search', 'invert': True, 'page': 'search', 'page_label': 'Search',
         'sub': {'of': 'finds', 'of_label': 'searches', 'and': 'weak', 'and_label': 'weak'},
         },
        {'type': 'kpi', 'id': 'human_wait', 'label': 'Human wait', 'place': _TILE_PLACE,
         'num': 'hr_human', 'den': 'hr_total', 'format': 'pct', 'invert': True,
         'source': 'time', 'sub_format': 'hour', 'page': 'time', 'page_label': 'Time',
         },
        # (f)5/6 — the `flags` widget: the rule list declared here, evaluated by the renderer
        # over the window's buckets and item maps so it re-slices with the interval and the
        # project filter. Every rule names its target `page` (the button and the sidebar
        # dot), the data its sentence reads (`source` + `num`/`den`, or a `check` over item
        # maps), and the severity: `tile` names a health tile while the checks carry their
        # own thresholds. `text`/`was`/`clear` are the line
        # templates the renderer fills: {t} {d} {p} {op} (num, den, the rate, the opposite
        # rate), {wt} {wd} {wp} (the previous window), {name} (the named culprit), {top}
        # (the other rows' line), {day} (the window's first data day).
        {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
         'place': {'h': 10, 'fit': True}, 'info': 'worst first · each line opens its page', 'clear': 'All clear',
         'rules': [
            {'id': 'integrate', 'tile': 'integrate_ok', 'page': 'deploy',
             'page_label': 'Deploy / integrate', 'short': 'integrate',
             'source': 'deploy', 'num': 'fail_runs', 'den': 'runs',
             'text': '{t} of {d} integrate runs failed ({p} %)',
             'clear': 'Integrate: {op} % of {d} runs landed',
             'culprits': [{'items': 'repos', 'slot': 2, 'label': 'Most failures'},
                           {'items': 'steps', 'slot': 1, 'label': 'failing step'}]},
            {'id': 'failing_tool', 'page': 'tools', 'page_label': 'Tools',
             'short': 'a failing tool', 'check': 'failing_tool',
             'source': 'tools', 'items': 'tools', 'runs': 0, 'fails': 1,
             # the ONE rule (model 30): the tools page groups and this flag read one number
             'red_runs': TOOL_STATS_TOOL_FAIL_RULES['red_runs'],
             'red_share': TOOL_STATS_TOOL_FAIL_RULES['red_share'],
             'red_mult': TOOL_STATS_TOOL_FAIL_RULES['red_mult'],
             'amber_share': TOOL_STATS_TOOL_FAIL_RULES['amber_share'],
             'text': '{name} failed {t} of {d} runs ({p} %)',
             'was': ' — was {wt} of {wd} ({wp} %)',
             'clear': 'No tool fails over {amber_share} % of its runs',
             'also': {'min_fails': 5, 'top': 2}},
            {'id': 'denies', 'tile': 'denies_converted', 'page': 'hooks',
             'page_label': 'Hooks', 'short': 'hook denies',
             'source': 'hooks', 'num': 'converted', 'den': 'denies',
             'text': '{d} hook denies, only {t} led to a search',
             'clear': 'Hook denies: {t} of {d} led to a search',
             'culprits': [{'items': 'hooks', 'slot': 0, 'label': 'Top hooks',
                            'extra_slot': 4, 'extra': '({e} released by a valve)'}]},
            {'id': 'tests', 'tile': 'tests_full_ok', 'page': 'clacoto',
             'page_label': 'Tests', 'short': 'test failures',
             'source': 'clacoto', 'num': 'full_fail', 'den': 'runs_full',
             'text': '{t} of {d} full test runs failed ({op} % pass)',
             'clear': 'Tests: {op} % of {d} full runs passed',
             'projects': {'num': 'full_fail', 'den': 'runs_full'}},
            {'id': 'retro', 'page': 'retro', 'page_label': 'Retro', 'short': 'retro loop',
             'check': 'retro_loop', 'source': 'retro',
             'text': '{retro_line}', 'clear': '{retro_line}'},
            {'id': 'misses', 'page': 'search', 'page_label': 'Search', 'short': 'search misses',
             'check': 'miss_repeats', 'source': 'search', 'items': 'misses', 'slot': 0,
             'amber_any': 2, 'red_distinct': 5,
             'text': 'the query “{name}” was missed {t} times ({d} distinct miss queries)',
             'clear': '{n} miss registry events, {d} distinct queries'},
            {'id': 'lint', 'page': 'code_lint', 'page_label': 'Code lint', 'short': 'lint debt',
             'check': 'debt_grew', 'source': 'code_lint', 'metric': 'lint_debt_total',
             'text': 'Lint debt grew to {t} (+{d} since {day})',
             'clear': 'Lint debt {t}, {d} since {day}'},
            {'id': 'wait', 'tile': 'human_wait', 'page': 'time', 'page_label': 'Time',
             'short': 'human wait',
             'source': 'time', 'num': 'hr_human', 'den': 'hr_total',
             'text': 'Human wait is {p} % of session time',
             'was': ' (was {wp} %)', 'clear': 'Human wait {p} % of session time'}]},
        # The redesign §b4: the load chart answers "is the load changing?" — the previous
        # window faded beside the current one (`compare`), stacked by tool origin in the
        # owner's search order (project first), no value labels, one tooltip per day carrying
        # the failed count (`tip_extra`), capped at 60 bars. `totals` draws the sums under
        # the chart: the window's runs with the percent delta, the project-tools share, and
        # the searches — with a note when the leftover bucket dominated the previous window.
        {'type': 'timeseries', 'id': 'activity', 'title': 'Tool runs per day',
         'info': 'previous window faded', 'compare': True, 'style': 'stack', 'cap': 60,
         'tip_extra': {'metric': 'failures', 'label': 'failed'},
         'series': [{'label': 'Project tools', 'metric': 'project_runs', 'kind': 'neutral'},
                     {'label': TOOL_STATS_ORIGIN_LABELS['layer'] + ' tools',
                      'metric': 'layer_runs', 'kind': 'neutral3'},
                     {'label': 'Plugin tools', 'metric': 'extension_runs',
                      'kind': 'neutral4'},
                     {'label': 'Package tools', 'metric': 'package_runs',
                      'kind': 'neutral2'}],
         'totals': [{'label': 'This window', 'metric': 'runs', 'delta': 'pct'},
                     {'label': 'Project tools share', 'num': 'project_runs', 'den': 'runs',
                      'format': 'pct', 'delta': 'pp'},
                     {'label': 'Searches', 'metric': 'searches', 'delta': 'pct',
                      'other_note': True}]},
        # (f)9/10 — Projects as one table: real projects sorted by the window's runs, the
        # leftover entries under one grey group header (collapsed), zero-run real projects in
        # one line. A numeric column carries the previous window in parentheses with the
        # delta coloured by `better`; `spark` draws the daily runs since the horizon (the
        # window's days solid, earlier faded); `status` reads "active today" / "quiet since
        # <day>" / "searches only"; the name click sets the global project filter.
        # `outcome_used/finds` replaces Hit rate (always ~100 % — owner decision 3), and
        # Search cards shown went back to the Search page.
        {'type': 'table', 'id': 'proj_table', 'title': 'Projects', 'items': 'projects',
         'place': {'h': 11, 'fit': True},
         'info': 'this window · (previous) · sparkline = runs per day since {day}',
         'hide_zero': ['runs', 'searches'], 'groups': True, 'idle_line': True,
         'idle_label': 'no runs or searches',
         'columns': [{'label': 'Project', 'key': 'key', 'status': True},
                      {'label': 'Tool runs', 'key': 'runs', 'delta': True},
                      {'label': 'Runs per day', 'spark': 'runs'},
                      {'label': 'Failing', 'key': 'failures', 'per': 'runs',
                       'format': 'pct', 'delta': True, 'better': 'down'},
                      {'label': 'Searches', 'key': 'searches', 'phone_hide': True},
                      {'label': 'Tool used after search', 'source': 'search',
                       'key': 'outcome_used', 'per': 'finds', 'format': 'pct',
                       'delta': True, 'better': 'up'},
                      {'label': 'Miss registry events', 'key': 'miss_events', 'delta': True,
                       'better': 'down'}]},
    ]}


def tool_stats_overview_section_collect(run: StatsRun) -> None:
    """Collect the overview section's data and items into the run.

    Search: collect overview stats section, overview report buckets.
    """
    return None
