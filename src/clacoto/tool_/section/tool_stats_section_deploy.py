"""Definition and collection of the deploy report section.

Search: deploy stats section definition and collection.
Documentation: tool_stats_sections
"""
from clacoto.tool_.section.tool_stats_section import StatsRun, _TILE_PLACE


def tool_stats_section_deploy_define(show_queries: bool) -> dict:
    """Return the deploy section definition.

    Search: deploy stats section definition, deploy report widgets.
    """

    return {'id': 'deploy', 'title': 'Deploy / integrate', 'group': 'Operations', 'order': 8,
     'description': 'Deploy and integrate runs, steps, branches, timings',
     # The guard-rail redesign (owner 21.12, dashboard-ux/deploy): the page answers "did the
     # machine land what it caught?" — every step row already journals a machine reason
     # code and a run id, so "why it failed" is data, not a guess; what the journal does
     # not know (was a landed commit pushed, where else a branch may have landed) is said
     # plainly instead of decorated.
     'no_area_titles': True,
     'loop': {'steps': [{'n': '8', 'label': 'Land'}],
              'parts': [{'label': 'integrate', 'kind': 'layer'},
                        {'label': 'deploy precheck', 'kind': 'layer'},
                        {'label': 'tests sandbox', 'kind': 'core'},
                        {'label': 'extension tests', 'kind': 'plugin'}]},
     'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['runs_day'],
                'below': ['steps_pipe', 'reasons_bars', 'speed_day', 'repos_table',
                          'branches_table', 'faillog', 'deploy_notes']},
     'widgets': [
        {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
         'place': {'h': 2, 'fit': True}},
        {'type': 'kpi', 'id': 'land_ok', 'label': 'Runs landed', 'place': _TILE_PLACE,
         'num': 'ok_runs', 'den': 'runs', 'format': 'pct',
         'spark': {'num': 'ok_runs', 'den': 'runs'}, 'anchor': 'repos_table',
         },
        {'type': 'kpi', 'id': 'run_p95', 'label': 'Run p95', 'place': _TILE_PLACE,
         'stat': 'p95', 'dur_keys_of': 'repos', 'format': 'sec', 'invert': True,
         'sub': {'of': 'runs', 'of_label': 'integrate runs'}, 'anchor': 'speed_day',
         },
        {'type': 'kpi', 'id': 'fail_reasoned', 'label': 'Failures with a reason',
         'place': _TILE_PLACE, 'num': 'fail_reasoned', 'den': 'steps_fail', 'format': 'pct',
         'sub': {'and': 'fail_plain', 'and_label': 'without a reason'},
         'anchor': 'reasons_bars'},
        {'type': 'kpi', 'id': 'runs', 'label': 'Runs', 'place': _TILE_PLACE,
         'metric': 'runs', 'sub': {'and': 'lands', 'and_label': 'land steps'},
         'spark': {'metric': 'runs'}, 'anchor': 'runs_day'},
        {'type': 'kpi', 'id': 'landed_branches', 'label': 'Landed branches',
         'place': _TILE_PLACE, 'agg': 'keys', 'items': 'branches', 'slot': 1,
         'sub': {'and': 'lands', 'and_label': 'land steps'},
         'tip': 'distinct branch names carried by OK runs — one branch once, however many '
                'runs landed it',
         'anchor': 'branches_table'},
        {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
         'place': {'h': 10, 'fit': True}, 'info': 'worst first · a line opens its block',
         'clear': 'All clear',
         'rules': [
            {'id': 'land', 'tile': 'land_ok', 'page': 'deploy', 'short': 'integrate runs',
             'num': 'fail_runs', 'den': 'runs',
             'text': '{t} of {d} integrate runs failed ({op} % landed)',
             'clear': 'Deploy: {op} % of {d} runs landed',
             'projects': {'num': 'fail_runs', 'den': 'runs'},
             'culprits': [{'items': 'steps', 'slot': 1, 'label': 'failing step'},
                          {'items': 'reasons', 'slot': 0, 'label': 'Top reason'}]},
            {'id': 'stuck', 'page': 'deploy', 'short': 'a repo that never lands',
             'check': 'no_lands', 'min_runs': 3,
             'text': '{name}: {t} integrate runs in the window, no land step succeeded',
             'clear': 'every repo that runs also lands'},
            {'id': 'reasons', 'tile': 'fail_reasoned', 'page': 'deploy',
             'short': 'failures without a reason', 'num': 'fail_plain', 'den': 'steps_fail',
             'text': '{t} of {d} failing steps carry no reason code',
             'clear': '{p} % of failing steps explain themselves'},
            {'id': 'slow', 'tile': 'run_p95', 'page': 'deploy', 'short': 'slow runs',
             'check': 'stat', 'stat': 'p95', 'dur_keys_of': 'repos', 'format': 'sec',
             'text': 'an integrate run runs {t} s at p95',
             'clear': 'integrate runs finish in {t} s p95'}]},
        {'type': 'timeseries', 'id': 'runs_day', 'title': 'Integrate runs per day',
         'compare': True, 'empty': True,
         'series': [{'label': 'Runs', 'metric': 'runs', 'kind': 'neutral'},
                    {'label': 'Failed', 'metric': 'fail_runs', 'kind': 'failure'}],
         'tip_extra': {'metric': 'lands', 'label': 'land steps'},
         'totals': [{'label': 'Runs', 'metric': 'runs', 'delta': 'pct'},
                    {'label': 'Landed', 'num': 'ok_runs', 'den': 'runs', 'format': 'pct',
                     'delta': 'pp'}]},
        # The run as a line of stages in code order; each stage carries its ok/fail row and
        # its p50 from the step seconds; a dashed arrow marks a step the failed runs of the
        # window never reached — the place where runs stop is the answer of this block.
        {'type': 'stagepipe', 'id': 'steps_pipe', 'title': 'The integrate steps',
         'items': 'steps', 'durs': True,
         'order': ['worktree', 'pick', 'precheck', 'test', 'lint', 'dependent', 'counters',
                   'checks', 'smoke', 'identity', 'land', 'bump', 'gc'],
         'note': 'ok · failed per step, ordered as the code runs them; a skipped step '
                 'measured nothing and stays out of p50'},
        {'type': 'bar', 'id': 'reasons_bars', 'title': 'Why runs failed', 'items': 'reasons',
         'slot': 0, 'top': 8, 'sort': 'desc',
         'note': 'the machine reason codes of the failing step rows — the error tails sit '
                 'in the console below'},
        {'type': 'timeseries', 'id': 'speed_day', 'title': 'Run seconds per day · p95',
         'info': 'one line per repo, p95 across the chart',
         'stat_lines': ['p95'], 'dur_from': 'repos', 'top': 6},
        {'type': 'table', 'id': 'repos_table', 'title': 'Repos', 'items': 'repos',
         'info': 'integrate runs of the window · spark is runs per day',
         'columns': [{'label': 'Repo', 'key': 'key', 'status': True},
                     {'label': 'Runs', 'key': 0, 'delta': True},
                     {'label': 'OK', 'key': 1, 'per': 0, 'format': 'pct', 'better': 'up'},
                     {'label': 'Failed', 'key': 2, 'delta': True, 'better': 'down'},
                     {'label': 'p95 sec', 'stat': 'p95', 'format': 'sec'},
                     {'label': 'Runs per day', 'spark': 0}]},
        {'type': 'table', 'id': 'branches_table', 'title': 'Branches', 'items': 'branches',
         'info': 'distinct branch names the runs named · OK counts the runs of that branch '
                 'that landed',
         'columns': [{'label': 'Branch', 'key': 'key'}, {'label': 'Runs', 'key': 0},
                     {'label': 'OK', 'key': 1}, {'label': 'Failed', 'key': 2}]},
        {'type': 'console', 'id': 'faillog', 'title': 'Failing steps · reason + error tail',
         'items': 'faillog', 'top': 8, 'newest': True},
        {'type': 'list', 'id': 'deploy_notes', 'title': 'How to read this',
         'lines': [
            'A run is the step rows of one deploy_integrate call (the run id the journal '
            'carries since the data fix of 20.12); it is OK when no step failed; skipped '
            'steps are counted but carry no duration',
            'Land steps count the OK rows of the land step — a batch run can land more than '
            'one head, so land steps can exceed runs; Landed branches counts the distinct '
            'branch names carried by OK runs (the Branches table). Whether a landed commit '
            'was later pushed is not journaled, so the page never claims it; a repo whose '
            'runs never land reads on the stuck flag — a dry/probe profile is a legitimate '
            'reason',
            'Canonical landing runs through deploy_integrate only; the retired '
            'land route left no journal, so it is simply not counted anywhere']},
    ]}


def tool_stats_section_deploy_collect(run: StatsRun) -> None:
    """Collect the deploy section's data and items into the run.

    Search: collect deploy stats section, deploy report buckets.
    """
    return None
