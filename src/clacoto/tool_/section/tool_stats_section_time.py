"""Definition and collection of the time report section.

Search: time stats section definition and collection.
Documentation: tool_stats_sections
"""
from clacoto.tool_.section.tool_stats_section import StatsRun
from clacoto.tool_.tool_stats_time import (TOOL_STATS_TIME_CATEGORIES,
                                               TOOL_STATS_TIME_ORDER)
from clacoto.tool_.tool_stats_time import (tool_stats_time_buckets,
                                           tool_stats_time_suites)


def tool_stats_section_time_define(show_queries: bool) -> dict:
    """Return the time section definition.

    Search: time stats section definition, time report widgets.
    """
    # Owner 18.12: Retro — ONE base-owned section merging the session's tool gaps (searches
    # answered nothing or weakly, tasks solved without a found tool, gate denies) with the
    # card retros of the core retro store (the OUT/IN hooks feed that one store; the base names
    # no extension). The centre is one ranked list of candidates to create or improve tools —
    # same intent, one row, counts per source, "improve <tool>" when a near existing tool answers
    # it (the search's own top hit, else the shared scorer). It rides the Usage group right
    # after Recipes: this is the feedback loop for search/tools/recipes.
    # The Time page (owner 19.12): where the wall clock of the Claude Code sessions goes. The
    # categories are `tool_stats_time`'s DATA TABLE, so the chart rows below are generated from it
    # — a new category is a new row there and lands in the donut, the day chart and the hour
    # profile without a line of page code. Day buckets carry additive HOURS (`hr_<category>`,
    # `hr_total`, `hr_active`, `hr_wait`); the item map `profile` is hour-of-day → the same
    # category columns; `ops` is the longest single operations with their seconds.
    return {'id': 'time', 'title': 'Time', 'group': 'Usage', 'order': 5,
     'description': 'Where session time goes: tools, tests, waits, thinking',
     # The Time redesign (group 3, model 32): the page answers "where does the lead's time go?"
     # in the approved order — one volume + four share tiles, ranked hbars with previous tick,
     # the stacked window, the projects table with sparklines, the heat map of the
     # top-ranked category, the longest operations and the background loops shown apart
     # (watcher sessions excluded from the lead totals).
     'no_area_titles': True,
     'layout': {'kind': 'chart-left-stack-right', 'left': 'time_cats',
                'below': ['time_day', 'time_projects', 'time_heat', 'time_ops',
                          'time_loops']},
     'widgets': [
        {'type': 'kpi', 'id': 'counted_hours', 'label': 'Counted time',
         'metric': 'hr_total', 'format': 'hour',
         'sub': {'sessions': True, 'left_open': 'hr_wait',
                 'left_open_label': 'h open-session wait, not counted (hr_wait)'},
         'spark': {'num': 'hr_total', 'den': 'hr_total'}, 'page': 'time',
         'page_label': 'Time'},
        {'type': 'kpi', 'id': 'time_poll', 'label': 'Pauses',
         'num': 'hr_poll', 'den': 'hr_total', 'format': 'pct', 'invert': True,
         'sub_format': 'hour',
         'page': 'time', 'page_label': 'Heat map'},
        {'type': 'kpi', 'id': 'time_subagent', 'label': 'Blocked on subagents',
         'num': 'hr_subagent', 'den': 'hr_total', 'format': 'pct', 'invert': True,
         'sub_format': 'hour',
         'page': 'cards', 'page_label': 'Subagents'},
        {'type': 'kpi', 'id': 'time_human', 'label': 'Human wait',
         'num': 'hr_human', 'den': 'hr_total', 'format': 'pct', 'invert': True,
         'sub_format': 'hour',
         'page': 'sessions', 'page_label': 'Sessions'},
        {'type': 'kpi', 'id': 'time_land', 'label': 'Landing / integrate',
         'num': 'hr_land', 'den': 'hr_total', 'format': 'pct', 'invert': True,
         'sub_format': 'hour',
         'dur_tip': 'land', 'page': 'deploy', 'page_label': 'Deploy / integrate'},
        # Every category: hours, share, previous tick; the long tail collapses.
        {'type': 'hbars', 'id': 'time_cats', 'title': 'Where the time goes',
         'metrics': [{'id': c, 'label': TOOL_STATS_TIME_CATEGORIES[c]['label'],
                      'metric': 'hr_' + c, 'kind': TOOL_STATS_TIME_CATEGORIES[c]['kind'],
                      }
                     for c in TOOL_STATS_TIME_ORDER],
         'den': 'hr_total', 'format': 'hour', 'min_cur': 0.5, 'min_prev': 2.0,
         'rest_label': 'Rest (smaller categories)'},
        {'type': 'timeseries', 'id': 'time_day', 'title': 'Time across the window',
         'style': 'stack', 'compare': True, 'format': 'hour', 'source': 'time',
         'series': [
            {'label': 'Subagents & background', 'metric': 'hr_subagent', 'kind': 'neutral4'},
            {'label': 'Pauses', 'metric': 'hr_poll', 'kind': 'cat11'},
            {'label': 'Human wait', 'metric': 'hr_human', 'kind': 'neutral2'},
            {'label': 'Model', 'metric': 'hr_model', 'kind': 'neutral'},
            {'label': 'Landing / integrate', 'metric': 'hr_land', 'kind': 'success'},
            {'label': 'Rest', 'kind': 'neutral3', 'metrics': [
                'hr_tests', 'hr_build', 'hr_vcs', 'hr_tools', 'hr_files', 'hr_web',
                'hr_shell', 'hr_other']}],
         'totals': [
            {'label': 'Counted', 'metric': 'hr_total', 'format': 'hour'},
            {'label': 'Polling', 'metric': 'hr_poll', 'format': 'hour'},
            {'label': 'Subagents', 'metric': 'hr_subagent', 'format': 'hour'}]},
        {'type': 'table', 'id': 'time_projects', 'title': 'Projects', 'items': 'projects',
         'source': 'time', 'groups': True, 'idle_line': True, 'metric_mode': True,
         'idle_label': 'no counted time',
         'activity_metric': 'hr_total', 'sort_metric': 'hr_total',
         'biggest_metrics': [{'metric': 'hr_' + c,
                              'label': TOOL_STATS_TIME_CATEGORIES[c]['label']}
                             for c in TOOL_STATS_TIME_ORDER],
         'place': {'w': 7},
         'columns': [
            {'label': 'Project', 'key': 'key'},
            {'label': 'Counted', 'key': 'hr_total', 'format': 'hour', 'delta': True,
             'better': 'down'},
            {'label': 'Polling', 'key': 'hr_poll', 'format': 'hour', 'delta': True,
             'better': 'down'},
            {'label': 'Subagent waits', 'key': 'hr_subagent', 'format': 'hour'},
            {'label': 'Human wait', 'key': 'hr_human', 'per': 'hr_total',
             'format': 'pct', 'phone_hide': True},
            {'label': 'Counted per day', 'key': 'spark', 'spark': 'hr_total'}]},
        {'type': 'heatmap', 'id': 'time_heat', 'title': 'When the top cut happens',
         'items': 'profile', 'category': 'first', 'unit': 'hour', 'facts': True,
         'den': 'hr_total',
         'categories': [
            {'id': c, 'label': TOOL_STATS_TIME_CATEGORIES[c]['label'],
             'metric': 'hr_' + c}
            for c in TOOL_STATS_TIME_ORDER],
         'place': {'w': 5}},
        {'type': 'table', 'id': 'time_ops', 'title': 'The longest single operations',
         'items': 'ops', 'cap': 12, 'place': {'w': 12},
         'tabs': {'key': 'cat_id', 'all': 'All categories',
                  'order': list(TOOL_STATS_TIME_ORDER),
                  'labels': {c: TOOL_STATS_TIME_CATEGORIES[c]['label']
                             for c in TOOL_STATS_TIME_ORDER}},
         'columns': [{'label': 'When', 'key': 'when'}, {'label': 'Project', 'key': 'project'},
                     {'label': 'Category', 'key': 'cat'},
                     {'label': 'Operation', 'key': 'head', 'mono': True},
                     {'label': 'Duration', 'key': 0, 'format': 'dur'}]},
        {'type': 'table', 'id': 'time_loops', 'title': 'Background loops (not in the ranking)',
         'items': 'loops_map', 'cap': 8, 'place': {'w': 12},
         'columns': [{'label': 'Loop session', 'key': 'key'},
                     {'label': 'Hours', 'key': 0, 'format': 'hour'},
                     {'label': 'Polling share', 'key': 1, 'format': 'pct'}]},
     ]}


def tool_stats_section_time_collect(run: StatsRun) -> None:
    """Collect the time section's data and items into the run.

    Search: collect time stats section, time report buckets.
    """
    if run.hourly:
        return
    from clacoto.tool_ import tool_stats as _stats

    run.time_sessions = _stats.tool_stats_time_collect(
        since=run.since, cache_path=run.time_cache_path, project=run.project,
        root=run.root, test_runs=tool_stats_time_suites(run.journal_all))
    tool_stats_time_buckets(run.time_sessions, run.data['time'], run.items['time'],
                            show_queries=run.show_queries)
