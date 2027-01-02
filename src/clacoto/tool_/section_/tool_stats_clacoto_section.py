"""Definition and collection of the clacoto report section.

Search: clacoto stats section definition and collection.
Documentation: stats_section
"""
from clacoto.tool_.section_.tool_stats_section import (StatsRun, _TILE_PLACE,
                                                         TOOL_STATS_SLOT_WAIT_BORN)
from clacoto.tool_.tool_stats_tests import TESTS_MEM_LOOK_RATIO
from clacoto_tools.config_.config_setting import config_setting_get
from clacoto.tool_.tool_stats_tests import (tool_stats_tests_callers_collect,
                                            tool_stats_tests_collect,
                                            tool_stats_tests_coverage_collect,
                                            tool_stats_tests_coverage_record,
                                            tool_stats_tests_heavy_collect,
                                            tool_stats_tests_remarkable_collect,
                                            tool_stats_tests_slots_state)


def tool_stats_clacoto_section_define(show_queries: bool) -> dict:
    """Return the clacoto section definition.

    Search: clacoto stats section definition, clacoto report widgets.
    """
    memory_fallback_mib = max(1, int(config_setting_get('tests.memory_limit_mb')))

    return {'id': 'clacoto', 'title': 'Tests', 'group': 'Quality', 'order': 5,
     'description': 'Suite runs, pass rate, coverage, memory, slots, slow tests',
     # The guard-rail redesign (owner 21.12, dashboard-ux/tests): the page answers "are the
     # suites healthy?" in the shared frame — verdict, four tiles, the flags feed beside
     # the runs chart, then speed, memory, the per-repo table, the failing console.
     # The 140-bar memory chart and the Heaviest runs table became ONE gauge bar per repo.
     'no_area_titles': True,
     'loop': {'steps': [{'n': '7', 'label': 'A card builds it'},
                        {'n': '8', 'label': 'Land'}],
              'parts': [{'label': 'tests sandbox', 'kind': 'core'},
                        {'label': 'integrate test step', 'kind': 'layer'},
                        {'label': 'isolation plugin', 'kind': 'plugin'}]},
     'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['runs_day'],
                'below': ['suite_day', 'fast_cmp', 'mem_gauge', 'slow_bars', 'repos_table',
                          'faillog', 'slots']},
     'widgets': [
        {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
         'place': {'h': 2, 'fit': True}},
        {'type': 'kpi', 'id': 'tests_full_ok', 'label': 'Full runs OK', 'place': _TILE_PLACE,
         'num': 'full_pass', 'den': 'runs_full', 'format': 'pct',
         'spark': {'num': 'full_pass', 'den': 'runs_full'}, 'anchor': 'repos_table',
         },
        {'type': 'kpi', 'id': 'suite_p95', 'label': 'Suite p95', 'place': _TILE_PLACE,
         'stat': 'p95', 'dur_key': 'full', 'format': 'sec', 'invert': True,
         'sub': {'of': 'runs_full', 'of_label': 'full runs'}, 'anchor': 'suite_day',
         },
        {'type': 'kpi', 'id': 'mem_vs_cap', 'label': 'Memory vs cap', 'place': _TILE_PLACE,
         'format': 'pct', 'invert': True, 'anchor': 'mem_gauge',
         'cap': {'items': 'mem_runs', 'slot': 0, 'limit': 'mem_cap_mib', 'fallback': memory_fallback_mib,
                 'look_ratio': TESTS_MEM_LOOK_RATIO},
         },
        {'type': 'kpi', 'id': 'coverage', 'label': 'Modules with a test', 'place': _TILE_PLACE,
         'num': 'cov_tested', 'den': 'cov_total', 'format': 'pct',
         'tip': {'num': 'cov_tested', 'den': 'cov_total'}, 'anchor': 'repos_table',
         },
        {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
         'place': {'h': 10, 'fit': True}, 'info': 'worst first · a line opens its block',
         'clear': 'All clear',
         'rules': [
            {'id': 'suite', 'tile': 'tests_full_ok', 'page': 'clacoto',
             'short': 'test failures', 'num': 'full_fail', 'den': 'runs_full',
             'text': '{t} of {d} full test runs failed ({op} % pass)',
             'clear': 'Tests: {op} % of {d} full runs passed',
             'projects': {'num': 'full_fail', 'den': 'runs_full'}},
            {'id': 'slowing', 'page': 'clacoto', 'short': 'the suite slows',
             'check': 'trend', 'stat': 'median', 'dur_key': 'full',
             'red_mult': 2, 'amber_mult': 1.5,
             'text': 'the median full run went from {t} s to {d} s in this window',
             'clear': 'Suite time is steady ({t} s to {d} s)',
             'clear_moved': 'Suite time went from {t} s to {d} s'},
            {'id': 'coverage', 'tile': 'coverage', 'page': 'clacoto', 'short': 'coverage',
             'num': 'cov_tested', 'den': 'cov_total',
             'text': '{t} of {d} tool modules have a co-located test ({p} %)',
             'clear': 'Coverage {p} % ({t} of {d} modules)'}]},
        # One stacked bar per day: a land run is full-suite or extension-only (the cross-tab
        # the record itself carries), precheck and manual rides are the other two triggers.
        # `fast` is a SUBSET of a land ride, never a fourth series — it rides in the totals
        # and the tooltip; the nightly lane says plainly that the job does not exist yet.
        {'type': 'timeseries', 'id': 'runs_day', 'title': 'Runs per day by trigger',
         'style': 'stack', 'compare': True, 'empty': True,
         'series': [{'label': 'Land · full suite', 'metric': 'runs_land_full',
                     'kind': 'neutral'},
                    {'label': 'Land · extension tests', 'metric': 'runs_land_ext',
                     'kind': 'neutral3'},
                    {'label': 'Precheck', 'metric': 'runs_precheck', 'kind': 'neutral2'},
                    {'label': 'Manual', 'metric': 'runs_manual', 'kind': 'success'},
                    {'label': 'Nightly', 'metric': 'runs_nightly', 'kind': 'neutral4',
                     'planned': '0 · no nightly job yet'}],
         'tip_extra': {'metric': 'full_fail', 'label': 'failed full runs'},
         'totals': [{'label': 'Runs', 'metric': 'runs', 'delta': 'pct'},
                    {'label': 'Started with `fast`', 'metric': 'runs_fast', 'delta': 'pct'}]},
        # Speed: p50/p95 lines of the full-suite seconds pooled over repos; the run count
        # of the day rides in the tooltip (a one-run day reads honestly).
        {'type': 'timeseries', 'id': 'suite_day',
         'title': 'Full-suite seconds per day · p50 · p95',
         'info': 'all repos pooled',
         'stat_lines': ['median', 'p95'], 'dur_key': 'full',
         'tip_extra': {'metric': 'runs_full', 'label': 'full runs'}},
        {'type': 'planned', 'id': 'fast_cmp', 'title': 'Fast vs full, the same day',
         'hidden': True,
         'text': 'A narrowed run journals its `fast` marker but no duration of its own, so '
                 'the fast-vs-full bar has no second bar to draw. Implementation: '
                 '`tool_stats_tests` records the partial-suite seconds beside the full ones.',
         'from': 'clacoto'},
        # One bar per repo against the cap the run actually got — the memory wall in one
        # glance; the tick is the look ratio the deploy precheck memory check warns at.
        {'type': 'gauge', 'id': 'mem_gauge', 'title': 'Suite memory: run peak vs its cap, MiB',
         'items': 'mem_runs', 'slot': 0, 'limit': 'mem_cap_mib', 'fallback': memory_fallback_mib,
         'look_ratio': TESTS_MEM_LOOK_RATIO, 'unit': 'MiB', 'top': 8,
         'note': 'the tallest run of the window per repo, against the MemoryMax that run ran '
                 f'under; a repo whose runs recorded no cap is drawn against '
                 f'{memory_fallback_mib:,} MiB and the bar says so'},
        {'type': 'bar', 'id': 'slow_bars', 'title': 'Slowest tests, median sec',
         'items': 'slowest', 'stat': 'median', 'top': 6},
        {'type': 'table', 'id': 'repos_table', 'title': 'Repos', 'items': 'projects',
         'info': 'this window · (previous window) · spark is runs per day', 'groups': True,
         'columns': [{'label': 'Repo', 'key': 'key', 'status': True},
                     {'label': 'Full runs', 'key': 'runs_full', 'delta': True,
                      'source': 'clacoto'},
                     {'label': 'OK', 'num': 'full_pass', 'den': 'runs_full',
                      'source': 'clacoto', 'format': 'pct', 'better': 'up'},
                     {'label': 'Failed', 'key': 'full_fail', 'source': 'clacoto',
                      'delta': True, 'better': 'down'},
                     {'label': 'p95 sec', 'stat': 'p95', 'dur_key': 'full',
                      'format': 'sec', 'phone_hide': True},
                     {'label': 'Tests', 'key': 'tests_collected', 'source': 'clacoto',
                      'agg': 'last', 'phone_hide': True},
                     {'label': 'Coverage', 'num': 'cov_tested', 'den': 'cov_total',
                      'source': 'clacoto', 'format': 'pct', 'phone_hide': True},
                     {'label': 'Runs per day', 'spark': 'runs'}]},
        {'type': 'console', 'id': 'faillog', 'title': 'Failing runs', 'items': 'faillog',
         'top': 8, 'newest': True},
        {'type': 'slots', 'id': 'slots', 'title': 'Full-suite slots', 'state': {},
         'wait_born': TOOL_STATS_SLOT_WAIT_BORN},
    ]}


def tool_stats_clacoto_section_collect(run: StatsRun) -> None:
    """Collect the clacoto section's data and items into the run.

    Search: collect clacoto stats section, clacoto report buckets.
    """
    if run.hourly:
        tool_stats_tests_collect(run.journal, run.data['clacoto'], run.items['clacoto'],
                                 bucket_key=run.bucket_key)
        tool_stats_tests_callers_collect(run.journal_all, run.data['clacoto'],
                                         run.items['clacoto'], bucket_key=run.bucket_key)
        tool_stats_tests_coverage_collect([], run.journal, run.data['clacoto'],
                                          now=run.now, bucket_key=run.bucket_key)
        return
    tool_stats_tests_collect(run.journal, run.data['clacoto'], run.items['clacoto'])
    tool_stats_tests_callers_collect(run.journal_all, run.data['clacoto'],
                                     run.items['clacoto'])
    tool_stats_tests_remarkable_collect(run.journal_all, run.items['clacoto'])
    tool_stats_tests_heavy_collect(run.journal_all, run.items['clacoto'])
    run.slots_live = tool_stats_tests_slots_state()
    pending_coverage = tool_stats_tests_coverage_collect(
        run.known_roots, run.journal, run.data['clacoto'], now=run.now, root=run.root)
    if run.record_coverage:
        tool_stats_tests_coverage_record(pending_coverage, run.journal_path)

    def _finish(sections, project_keys, day_list):
        section = next((s for s in sections if s.get('id') == 'clacoto'), None)
        if section is None:
            return
        for widget in section.get('widgets') or []:
            if widget.get('id') == 'slots':
                widget['state'] = run.slots_live

    run.finishers.append(_finish)
