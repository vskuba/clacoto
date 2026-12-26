"""Definition and collection of the search report section.

Search: search stats section definition and collection.
Documentation: tool_stats_sections
"""
from clacoto.tool_.section.tool_stats_section import StatsRun, _TILE_PLACE
from clacoto.tool_.tool_stats_memory import tool_stats_memory_collect


def tool_stats_search_section_define(show_queries: bool) -> dict:
    """Return the search section definition.

    Search: search stats section definition, search report widgets.
    """
    # The redesign (dashboard-ux, owner 20.12): the page answers "does a need find its tool? is
    # memory answering repeats?" — six tiles, the after-search pipeline, the outcome mix, the
    # needs table and the memory block. The 13 KPIs, the funnel, the memory kpilist, the raw
    # 40-row log and the methodology prose leave: the funnel became the pipeline, the log a
    # drawer, the prose About's (About owns the method now).
    return {'id': 'search', 'title': 'Search', 'group': 'Usage', 'order': 3,
     'description': 'Does a need find its tool; is memory answering repeats',
     'loop': {'steps': [{'n': '2', 'label': 'Search'},
                        {'n': '3', 'label': 'Outcome memory'},
                        {'n': '10', 'label': 'Found next time'}],
              'parts': [{'label': 'search', 'kind': 'core'},
                        {'label': 'outcome memory', 'kind': 'core'}]},
     'no_area_titles': True,
     'layout': {'kind': 'chart-left-stack-right', 'above': ['after'],
                'left': 'outcomes_day', 'right': ['outcomes_share'],
                'below': ['needs', 'mem_facts', 'mem_day', 'memory_list',
                          'searchlog']},
     'widgets': [
        {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'mode': 'tiles', 'area': 'kpis',
         'place': {'h': 2, 'fit': True},
         'head': {'bad': 'Memory answers no repeat',
                  'warn': 'Searches find a tool, the outcome needs a look',
                  'good': 'Searches find their tool and repeats answer'},
         'sentence': {'any': '{answered} of {checks} memory checks answered; '
                             '{used_pct} % of searches end with the found tool running; '
                             '{solved_pct} % end without a tool.'}},
        # (f)2 — six tiles: misses (with the ×2-repeats red rule), weak, the two outcome halves
        # (tool used ≥ 40 %, solved without a tool ≤ 15 %), memory answered (red at zero, amber
        # under a fifth), and the volume `flat`.
        # Two different numbers, two tiles: the miss registry's events/distinct queries and
        # the genuinely zero-hit searches. `miss_new` counts each registry key once (the
        # distinct-query count over the model window); putting miss_events over `finds`
        # would read "25 of 963 returned nothing" — false, only 4 did.
        {'type': 'kpi', 'id': 's_miss', 'label': 'Miss registry events', 'place': _TILE_PLACE,
         'metric': 'miss_events', 'invert': True,
         # Never over the 963 finds: the registry's events are not zero-hit searches.
         'sub': {'and': 'miss_new', 'and_label': 'distinct queries'},
         'goto': 'needs', 'go': 'Needs without a tool ↓'},
        {'type': 'kpi', 'id': 's_zero', 'label': 'Zero-hit searches', 'place': _TILE_PLACE,
         'metric': 'zero', 'invert': True,
         'sub': {'of': 'finds', 'of_label': 'searches', 'and': 'weak', 'and_label': 'weak'},
         'goto': 'needs', 'go': 'Needs without a tool ↓'},
        {'type': 'kpi', 'id': 's_weak', 'label': 'Weak result', 'place': _TILE_PLACE,
         'num': 'weak', 'den': 'finds', 'format': 'pct', 'invert': True,
         'goto': 'needs',
         'go': 'Needs without a tool ↓'},
        {'type': 'kpi', 'id': 's_used', 'label': 'Tool used after search', 'place': _TILE_PLACE,
         'num': 'outcome_used', 'den': 'finds', 'format': 'pct',
         'spark': {'num': 'outcome_used', 'den': 'finds'},
         'goto': 'after',
         'go': 'After each search ↓'},
        {'type': 'kpi', 'id': 's_solved', 'label': 'Solved without a tool', 'place': _TILE_PLACE,
         'num': 'outcome_solved', 'den': 'finds', 'format': 'pct', 'invert': True,
         'goto': 'after',
         'go': 'After each search ↓'},
        {'type': 'kpi', 'id': 's_mem', 'label': 'Memory answered', 'place': _TILE_PLACE,
         'num': 'memory_answered', 'den': 'memory_total', 'format': 'pct',
         'since': 'memory_total', 'tip': {'num': 'memory_answered', 'den': 'memory_total'},
         'na': '—',
         'goto': 'mem_facts', 'go': 'Search memory ↓'},
        {'type': 'kpi', 'id': 's_volume', 'label': 'Searches', 'place': _TILE_PLACE,
         'metric': 'finds', 'state': 'flat', 'per_bucket': True, 'goto': 'after',
         'go': 'After each search ↓'},
        {'type': 'flags', 'id': 'flags', 'bare': True, 'title': 'Search flags',
         'rules': [
            {'id': 'misses', 'page': 'search', 'page_label': 'Search', 'short': 'search misses',
             'check': 'miss_repeats', 'source': 'search', 'items': 'misses', 'slot': 0,
             'amber_any': 2, 'red_distinct': 5,
             'text': 'the query “{name}” was missed {t} times ({d} miss queries)',
             'clear': '{d} miss queries, {t} not-found events'}]},
        # (f)3 — the pipeline: one need, did memory answer, what the ranking offered, what ran
        # next, what was learned. A stage states by the tile rule it mirrors; the arrow out of a
        # red stage is dashed red, and the break note names the cause with numbers.
        {'type': 'pipeline', 'id': 'after', 'title': 'What happens after a search',
         'info': 'one need → memory → ranking → what ran next (15 min) → what was learned',
         'cols': 5, 'place': {'h': 7, 'fit': True},
         'stages': [
            {'step': '1 · Need', 'title': 'Searches', 'value': {'metric': 'finds'},
             'rows': [{'label': 'per project', 'split': 'projects'}],
             'who': 'by sessions · probes and card sessions left out'},
            {'step': '2 · Memory', 'title': 'Repeat answered first',
             'value': {'num': 'memory_answered', 'of': 'memory_total', 'of_word': 'checked'},
             'rows': [{'label': 'exact intent', 'metric': 'memory_trusted'},
                      {'label': 'similar wording', 'metric': 'memory_similar'},
                      {'label': 'result cache hit', 'metric': 'cache_hits'},
                      {'label': 'records in this project', 'agg': 'memory_records'}],
             'mirrors': 's_mem', 'who': 'by core · outcome memory · flags since 18 Dec',
             'goto': 'mem_facts'},
            {'step': '3 · Ranking', 'title': 'Tool offered', 'value': {'metric': 'finds'},
             'rows': [{'label': 'confident', 'num': 'shown_confident', 'den': 'shown_verdict',
                       'word': 'rated'},
                      {'label': 'weak', 'metric': 'weak'},
                      {'label': 'zero results', 'metric': 'zero'}],
             'mirrors': 's_weak',
             'who': 'by core · search · project → plugins → layer', 'goto': 'needs'},
            {'step': '4 · Next step', 'title': 'What ran',
             'value': {'metric': 'outcome_used', 'unit_word': 'used the found tool'},
             'rows': [{'label': 'other tool (inferred)', 'metric': 'outcome_other'},
                      {'label': 'unclear', 'metric': 'outcome_unclear'},
                      {'label': 'own code / shell / answer', 'metric': 'outcome_solved'},
                      {'label': 'nothing', 'metric': 'outcome_nothing'},
                      {'label': 'chosen', 'metric': 'chosen'},
                      {'label': 'used after pick', 'metric': 'used_after_pick'},
                      {'label': 'picked from list', 'num': 'choice_picked',
                       'den': 'choice_total', 'word': 'picked'},
                      {'label': 'rank 1 pick', 'num': 'choice_rank1',
                       'den': 'choice_ranked', 'word': 'ranked'},
                      {'label': 'none_fit', 'metric': 'none_fit'}],
             'mirrors': 's_used', 'who': 'usage runs + transcripts · 15-min window',
             'goto': 'outcomes_day'},
            {'step': '5 · Learned', 'title': 'Outcome memory events',
             'value': {'metric': 'mem_trusted_new', 'unit_word': 'trusted events'},
             'rows': [{'label': 'draft events', 'metric': 'mem_draft'},
                      {'label': 'demoted events', 'metric': 'mem_demoted'},
                      {'label': 'draft events with no project', 'metric': 'mem_nop',
                       'word': 'draft events'}],
             'mirrors': 's_mem', 'who': 'stop-time confirm + card retros', 'goto': 'mem_day'}],
         'note': {'when': 'mirrors_bad', 'lead': 'Memory is asked but cannot answer.',
                  'text': '{answered} of {checks} checks answered from the store; '
                          '{nop_drafts} draft events were written with no project.'}},
        # (f)4 — the outcome mix: five kinds stacked per day against the previous window (the
        # hues are the kit's `--o-*` kinds — one colour per meaning, legend always on), the
        # share as two 100 % rows plus the percent hbars, and the honest “unclear” note.
        {'type': 'timeseries', 'id': 'outcomes_day', 'title': 'Outcome per day',
         'compare': True, 'style': 'stack', 'cap': 60,
         'info': 'previous window faded',
         'legend_outcome': True,
         'series': [{'label': 'Found tool used', 'metric': 'outcome_used', 'kind': 'used'},
                    {'label': 'Other tool (inferred)', 'metric': 'outcome_other', 'kind': 'other'},
                    {'label': 'Unclear', 'metric': 'outcome_unclear', 'kind': 'unclear'},
                    {'label': 'Without a tool', 'metric': 'outcome_solved', 'kind': 'solved'},
                    {'label': 'Nothing', 'metric': 'outcome_nothing', 'kind': 'nothing'}]},
        {'type': 'share', 'id': 'outcomes_share', 'title': 'Outcome share',
         'info': 'this window vs previous',
         'parts': [{'label': 'Found tool used', 'metric': 'outcome_used', 'kind': 'used'},
                   {'label': 'Other tool (inferred)', 'metric': 'outcome_other', 'kind': 'other'},
                   {'label': 'Unclear', 'metric': 'outcome_unclear', 'kind': 'unclear'},
                   {'label': 'Without a tool', 'metric': 'outcome_solved', 'kind': 'solved'},
                   {'label': 'Nothing', 'metric': 'outcome_nothing', 'kind': 'nothing'}],
         'note': '“Unclear” = a tool ran, but too late or in another namespace to link it.',
         'place': {'h': 7, 'fit': True}},
        # (f)5 — needs that did not get their tool: rows merged by the memory intent id (the
        # wordings of one need answer as one row), grouped Found-not-used / Ranking miss /
        # Weak / Not found; the offered chain and the outcome mini-stack ride the kit builders;
        # the “Do” line names the action (add a phrase / create a tool → Retro).
        {'type': 'needs', 'id': 'needs', 'title': 'Needs that did not get their tool',
         'info': 'grouped by need · wordings of one intent merged · newest first', 'cap': 12,
         'groups': [{'key': 'offered', 'title': 'Found, not used', 'sev': 'warn',
                     'rule': {'verdict': 'confident', 'outcome': 'not_used'},
                     'note': 'the right tool was offered and confident, but did not run'},
                    {'key': 'ranking', 'title': 'Ranking miss', 'sev': 'warn',
                     'items': 'ranking',
                     'note': 'offered X, a different tool in the same namespace ran within 5 min'},
                    {'key': 'weak', 'title': 'Weak result', 'sev': '', 'rule': {'verdict': 'weak'},
                     'note': 'the queries themselves'},
                    {'key': 'miss', 'title': 'Not found', 'sev': 'good', 'items': 'misses',
                     'note': '{n} this week', 'prev_top': 3, 'quiet': 'quiet since {day}'}],
         'empty': 'every need got its tool this window', 'place': {'h': 10, 'fit': True}},
        # (f)6 — search memory: three facts about the store as it stands (records per store,
        # the kind split, the reads), the lifecycle events per day, and the records themselves —
        # Fix/Forget unchanged. The flag lines name the store's own weaknesses.
        {'type': 'facts', 'id': 'mem_facts', 'title': 'Search memory store',
         'info': 'the store as it stands · event counts below are the journal flow, not store size',
         'map': 'memory',
         'facts': [{'label': 'Records', 'split': 'project'},
                   {'label': 'Kind', 'split': 'kind'},
                   {'label': 'Read', 'rows': 'reads'}],
         'notes': [{'metric': 'mem_nop', 'of': 'mem_draft',
                    'text': '{n} of {d} draft events were written with no project — '
                            'they cannot answer a project\'s repeat search.'},
                   {'agg': 'mem_own',
                    'text': '{n} of {records} records point to own code, not to a tool.'}],
         'place': {'h': 6, 'fit': True}},
        {'type': 'timeseries', 'id': 'mem_day', 'title': 'Memory events per day',
         'style': 'stack', 'cap': 60,
         'info': 'journal transitions, not the store size — the store is the list below',
         'series': [{'label': 'Draft events', 'metric': 'mem_draft', 'kind': 'neutralbar'},
                    {'label': 'Trusted events', 'metric': 'mem_trusted_new', 'kind': 'used'},
                    {'label': 'Demoted events', 'metric': 'mem_demoted', 'kind': 'failure'}]},
        {'type': 'memory', 'id': 'memory_list', 'title': 'Learned outcomes — current store',
         'map': 'memory',
         'filter': True, 'compact': True, 'help': [
              'One row is one learned outcome: a trusted record in a project\'s '
              '.clacoto/memory/<id>.json — the OUTCOME a search learned and shows first '
              'whenever the same intent (or a wording that ranks to it) comes up again. '
              'The list is the store AS IT STANDS, not the window\'s flow.',
              'Fix rewrites the Outcome phrase in place; Forget drops the pattern and its '
              'local state. Both go through the dashboard server into the record\'s OWN '
              'project store; with the server offline nothing changes and the button says so.']},
        # The raw log moved out of the page body into a drawer under the needs table (the
        # design §3): the rows are the same console lines, folded behind a click.
        # Item 7: left mark = confidence, right mark = outcome; `tool` is the OFFERED top
        # hit and `used_tool` is the outcome's used tool, never the same field.
        {'type': 'searchlog', 'id': 'searchlog', 'title': 'Raw search log',
         'items': 'searchlog', 'top': 40, 'drawer': True,
         'label_tool': 'Offered top hit', 'label_used': 'Other tool used',
         'label_outcome': 'Outcome', 'mark_left': 'confidence', 'mark_right': 'outcome'},
    ]}


def tool_stats_search_section_collect(run: StatsRun) -> None:
    """Collect the search section's data and items into the run.

    Search: collect search stats section, search report buckets.
    """
    if run.hourly:
        return
    tool_stats_memory_collect(run.events, run.root, run.items['search'],
                              show_queries=run.show_queries)
