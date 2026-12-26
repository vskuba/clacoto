"""Definition and collection of the hooks report section.

Search: hooks stats section definition and collection.
Documentation: tool_stats_sections
"""
from clacoto.tool_.section.tool_stats_section import StatsRun, _TILE_PLACE


def tool_stats_hooks_section_define(show_queries: bool) -> dict:
    """Return the hooks section definition.

    Search: hooks stats section definition, hooks report widgets.
    """

    return {'id': 'hooks', 'title': 'Hooks & gates', 'group': 'Quality', 'order': 6,
     'description': 'Hook fires, gate denies, valves and event timings',
     # The guard-rail redesign (owner 21.12, dashboard-ux/hooks): the page answers "does the
     # wall work?" — a deny that changes nothing is the failure mode, so the first tile is
     # FOLLOWED (the gate's own rule applied), not "a search happened somewhere".
     'no_area_titles': True,
     'loop': {'steps': [{'n': '1', 'label': 'A need'}, {'n': '3', 'label': 'Outcome memory'}],
              'parts': [{'label': 'hooks & gates', 'kind': 'core'},
                        {'label': 'plugin gates', 'kind': 'plugin'},
                        {'label': 'plugin hooks', 'kind': 'plugin'}]},
     'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['denies_day'],
                'below': ['deny_pipe', 'gates_table', 'events_day', 'events_table',
                          'checks_gauge', 'valves_bar', 'stray_table', 'hooks_notes']},
     'widgets': [
        {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
         'place': {'h': 2, 'fit': True}},
        {'type': 'kpi', 'id': 'denies_followed', 'label': 'Denies followed',
         'place': _TILE_PLACE, 'num': 'followed', 'den': 'denies', 'format': 'pct',
         'spark': {'num': 'followed', 'den': 'denies'},
         'sub': {'of': 'searched', 'of_label': 'searched within 10 min'},
         'anchor': 'deny_pipe'},
        {'type': 'kpi', 'id': 'second_try', 'label': 'Second try passes',
         'place': _TILE_PLACE, 'num': 'second_try', 'den': 'cancel_once', 'format': 'pct',
         'spark': {'num': 'second_try', 'den': 'cancel_once'}},
        {'type': 'kpi', 'id': 'valve_after_deny',
         'label': 'Valve right after a deny', 'place': _TILE_PLACE,
         'metric': 'valve_after_deny', 'invert': True, 'anchor': 'gates_table',
         },
        {'type': 'kpi', 'id': 'hook_over_budget', 'label': 'Fires over budget',
         'place': _TILE_PLACE, 'num': 'overruns', 'den': 'hook_fires', 'format': 'pct',
         'invert': True, 'spark': {'num': 'overruns', 'den': 'hook_fires'},
         'anchor': 'events_day'},
        {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
         'place': {'h': 10, 'fit': True}, 'info': 'worst first · a line opens its block',
         'clear': 'All clear',
         'rules': [
            {'id': 'followed', 'tile': 'denies_followed', 'page': 'hooks',
             'short': 'gates block without effect', 'num': 'followed', 'den': 'denies',
             'text': 'of {d} gate denies only {t} did what the gate asked',
             'clear': 'gate denies: {t} of {d} followed',
             'culprits': [{'items': 'gates', 'slot': 0, 'label': 'Top gates',
                           'extra_slot': 7, 'extra': '{e} followed'}]},
            {'id': 'valve', 'tile': 'valve_after_deny', 'page': 'hooks',
             'short': 'a valve right after a deny', 'metric': 'valve_after_deny',
             'text': '{t} valve release(s) came minutes after a deny of the same gate — the '
                     'gate was stepped around, not heeded',
             'clear': 'no valve was used right after a deny'},
            {'id': 'stray', 'page': 'hooks', 'short': 'stray-file facts',
             'metric': 'stray_events', 'amber_any': 1,
             'text': '{t} stray-file facts: writes landing outside any project folder',
             'clear': 'no stray-file facts in this window'}]},
        # Denies split by what the gate ASKS (search / redirect / retry / undeclared): the
        # stack shows which kind of wall is doing the blocking; `followed` rides the tooltip.
        {'type': 'timeseries', 'id': 'denies_day', 'title': 'Denies per day by gate kind',
         'style': 'stack', 'empty': True,
         'series_by': {'items': 'gates', 'slot': 0, 'meta': 'kind',
                       'order': ['search', 'redirect', 'retry', 'undeclared', 'plugin']},
         'tip_extra': {'metric': 'followed', 'label': 'followed'},
         'totals': [{'label': 'Denies', 'metric': 'denies', 'delta': 'pct'},
                    {'label': 'Followed', 'num': 'followed', 'den': 'denies',
                     'format': 'pct', 'delta': 'pp'}]},
        # The funnel in one line, each stage measured on the same denies; the last stage is
        # honestly NEW: the retry that passes stays unjournaled until the second allow is a row.
        {'type': 'stagepipe', 'id': 'deny_pipe', 'title': 'What happens after a deny',
         'stages': [{'label': 'Denied', 'metric': 'denies'},
                    {'label': 'Searched within 10 min', 'metric': 'searched'},
                    {'label': 'Followed the gate', 'metric': 'followed'},
                    {'label': 'Second try passes', 'metric': 'second_try'}],
         'note': 'searching is the RIGHT answer only for a search gate; "Followed" applies '
                 'each gate’s own declared rule — delegate, wait and deploy ask for their '
                 'own action'},
        {'type': 'table', 'id': 'gates_table', 'title': 'Gates', 'items': 'gates',
         'groups': 'kind',
         'info': 'grouped by what the gate asks the agent to do · Asks counts gate decisions '
                 'with verdict=ask only; a hook block (the loop gate) is journaled as a '
                 'deny or a cancel-once — the deny reads under Denies, the cancel-once '
                 'under Cancel-once (a cancel is not a deny), never under Asks',
         'columns': [{'label': 'Gate', 'key': 'key'},
                     {'label': 'Gate asks', 'key': 1},
                     {'label': 'Denies', 'key': 0, 'delta': True},
                     {'label': 'Cancel-once', 'key': 2, 'phone_hide': True},
                     {'label': 'Valves', 'key': 4},
                     {'label': 'Followed', 'key': 7},
                     {'label': 'Second try', 'key': 8, 'phone_hide': True},
                     {'label': 'Denies per day', 'spark': 0}]},
        {'type': 'timeseries', 'id': 'events_day', 'title': 'Event time per day · p95 ms',
         'info': 'one line per hook event, busiest first',
         'stat_lines': ['p95'], 'dur_from': 'events', 'top': 5},
        {'type': 'table', 'id': 'events_table', 'title': 'Events', 'items': 'events',
         'columns': [{'label': 'Event', 'key': 'key'}, {'label': 'Fires', 'key': 0},
                     {'label': 'Overruns', 'key': 1}, {'label': 'Cuts', 'key': 2,
                                                            'phone_hide': True},
                     {'label': 'Budget ms', 'meta': 'budget_ms'},
                     {'label': 'p95 ms', 'stat': 'p95'}]},
        # Every check against the budget it is REGISTERED with (the registry budget; the
        # event budget only as fallback) — a check at 100 ms inside a 100 ms budget is
        # green even when the event total ran long.
        {'type': 'gauge', 'id': 'checks_gauge', 'title': 'Check time vs its budget · p95 ms',
         'items': 'checks', 'stat': 'p95', 'limit_meta': 'budget_ms', 'unit': 'ms', 'top': 8,
         'note': 'p95 over the window against the budget the check is registered with; the '
                 '×n badge counts how many times over the budget the check runs'},
        {'type': 'bar', 'id': 'valves_bar', 'title': 'Valves used', 'items': 'valve_names',
         'value': 0, 'top': 10},
        {'type': 'table', 'id': 'stray_table', 'title': 'Stray-file gate facts',
         'items': 'stray_facts', 'columns': [{'label': 'Fact', 'key': 'key'},
                                             {'label': 'Count', 'key': 0}]},
        {'type': 'list', 'id': 'hooks_notes', 'title': 'How to read this', 'lines': [
            'Denies followed applies the gate’s own declared rule, so a delegate-ask deny '
            'is followed when the delegation happened, not when someone searched',
            'Searched within 10 min is shown as the sub-line only: it is the right measure '
            'for search gates, the wrong promise for the rest',
            'Asks counts gate decisions with verdict=ask only; a hook block (the creation '
            'loop gate) is journaled as a deny or a cancel-once (a cancel is not a deny) '
            '— it reads in the loop row under Denies or Cancel-once, never under Asks',
            'Valve right after a deny: an allow released within 10 min of a deny of the same '
            'gate in the same session — the false-positive signal the owner asked to see',
            'Budgets: checks are measured against the budget the registry declares; p50/p95 '
            'are nearest-rank quantiles over the milliseconds of the window; record-cap cuts '
            'count checks stopped over the record ceiling',
            'Source: the unified event journal (hook.timing, gate.decision, gate.stray_file, '
            'find.show, tool.run); live events only']},
    ]}


def tool_stats_hooks_section_collect(run: StatsRun) -> None:
    """Collect the hooks section's data and items into the run.

    Search: collect hooks stats section, hooks report buckets.
    """
    return None
