"""Definition and collection of the retro report section.

Search: retro stats section definition and collection.
Documentation: stats_section
"""
from clacoto.tool_.section_.tool_stats_section import StatsRun, _TILE_PLACE
from clacoto.tool_.tool_stats_base import (TOOL_STATS_EXTERNAL_BUCKET,
                                           TOOL_STATS_LAYER_BUCKET,
                                           TOOL_STATS_LEGACY_BUCKET,
                                           TOOL_STATS_OTHER_BUCKET)
from clacoto.tool_.tool_stats_retro import (tool_stats_retro_collect,
                                            tool_stats_retro_decisions)


def tool_stats_retro_section_define(show_queries: bool) -> dict:
    """Return the retro section definition.

    Search: retro stats section definition, retro report widgets.
    """

    return {'id': 'retro', 'title': 'Retro', 'group': 'Usage', 'order': 5,
     'description': 'What the retro loop took in, decided and changed',
     'no_area_titles': True,
     'layout': {'kind': 'chart-left-stack-right', 'left': 'retro_input',
                'right': ['retro_out_states', 'retro_settled', 'retro_tools'],
                'below': ['retro_decide', 'retro_card_kinds', 'retro_card_totals',
                          'retro_hooks', 'retro_sinks_day', 'retro_suggestions',
                          'retro_sinks']},
     'areas': [
        {'id': 'kpis', 'title': 'Loop health', 'widgets': [
            'retro_verdict', 'last_retro', 'signals_collected', 'signals_decisions',
            'decisions_waiting', 'last_settled']},
        {'id': 'flow', 'title': 'How the retro works',
         'widgets': ['retro_pipe']},
        {'id': 'charts', 'title': 'When does it run?', 'widgets': [
            'retro_input', 'retro_heat', 'retro_facts']},
        {'id': 'side', 'title': 'What came out', 'widgets': [
            'retro_out_states', 'retro_settled', 'retro_tools']},
        {'id': 'wide', 'title': 'Decide and friction', 'widgets': [
            'retro_decide', 'retro_card_kinds', 'retro_card_totals', 'retro_hooks',
            'retro_sinks_day', 'retro_suggestions', 'retro_sinks']},
     ],
     'footer': {'text': 'How the retro block, the signals and the weights work: ',
                'href': 'about.html#retro-loop', 'label': 'About Clacoto → Retro loop'},
     'widgets': [
        # — 1. the verdict reads the loop's own six rules, shared with the Overview flag.
        {'type': 'verdict', 'id': 'retro_verdict', 'title': 'Is the loop working end to end?',
         'head': 'The loop needs attention',
         'head_ok': 'Loop healthy: {signals} signals → {decisions} decisions → {settled} settled',
         'rules': [
            {'id': 'cards_alive', 'short': 'card retros alive', 'page': 'retro',
             'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
             'rule': 'cards_alive'},
            {'id': 'card_signals', 'short': 'card signals → decisions', 'page': 'retro',
             'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
             'rule': 'card_signals'},
            {'id': 'cards_report', 'short': 'cards report what happened', 'page': 'retro',
             'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
             'rule': 'cards_report'},
            {'id': 'decisions_wait', 'short': 'decisions wait', 'page': 'retro',
             'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
             'rule': 'decisions_wait'},
            {'id': 'settle_age', 'short': 'settle age', 'page': 'retro',
             'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
             'rule': 'settle_age'},
            {'id': 'accepted_not_done', 'short': 'accepted not done', 'page': 'retro',
             'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
             'rule': 'accepted_not_done'},
         ],
         'pill_rules': ['card_signals', 'cards_report', 'decisions_wait'],
         'place': {'h': 2, 'fit': True}},
        # — 2. five loop-health tiles.
        {'type': 'kpi', 'id': 'last_retro', 'label': 'Last card retro',
         'place': _TILE_PLACE, 'source': 'retro',
         'meta_key': 'last_record_t', 'format': 'last_record',
         'sub': {'text': '{records_n} records from {cards_n} cards'},
         'page': 'retro', 'page_label': 'Retro'},
        {'type': 'kpi', 'id': 'signals_collected', 'label': 'Signals collected',
         'place': _TILE_PLACE, 'source': 'retro', 'metric': 'signals',
         'sub': {'text': '{card_items_n} from cards · {sessions_signals_n} from sessions'},
         'page': 'retro', 'page_label': 'Retro'},
        {'type': 'kpi', 'id': 'signals_decisions', 'label': 'Card signals → decisions',
         'place': _TILE_PLACE, 'source': 'retro',
         'report_key': 'counts.by_source.contributed', 'ratio_metric': 'card_items',
         'format': 'pct', 'page': 'retro', 'page_label': 'Retro',
         'sub': {'text': '{contributed_n} of {card_items_n}'}},
        {'type': 'kpi', 'id': 'decisions_waiting', 'label': 'Decisions waiting',
         'place': _TILE_PLACE, 'source': 'retro',
         'report_key': 'counts.active', 'page': 'retro', 'page_label': 'Retro',
         'sub': {'text': '{new_create_n} candidate · {new_improve_description_n} existing tool · '
                          '{new_fix_n} fix · {new_remove_merge_n} remove'},
         'delta_text': 'oldest waits {oldest_wait_days} d'},
        {'type': 'kpi', 'id': 'last_settled', 'label': 'Last settled',
         'place': _TILE_PLACE, 'source': 'retro',
         'settle_key': 'last', 'format': 'date_short', 'page': 'retro',
         'page_label': 'Retro',
         'sub': {'text': '{settle_last_count_n} settled that day ({settle_last_action})'},
         'delta_text': '{settle_last_days} d ago'},
        # — 3. the six-step pipeline, the arrow after step 3 red while signals do not reach.
        {'type': 'pipeline', 'id': 'retro_pipe',
         'title': "How the retro works, with this window's counts",
         'source': 'retro', 'place': {'w': 12, 'h': 8},
         'note': {'sev': 'info', 'lead': 'One engine:',
                  'text': 'the page reads the same decisions report as cct usage --decisions; '
                          'card retros enter through the core store, never a plugin feed.'},
         'stages': [
            {'step': '1', 'title': 'Sources', 'value_metric': 'cards', 'unit': 'cards',
             'sub_metric': 'records', 'sub_label': 'records', 'who': 'DSH + extensions',
             'rows': [{'label': 'Main sessions', 'sessions': True},
                      {'label': 'Card retros', 'metric': 'cards'},
                      {'label': 'Blocks without items', 'metric': 'records_empty'}]},
            {'step': '2', 'title': 'Retro records', 'value_metric': 'records',
             'unit': 'records', 'sub_metric': 'card_items', 'sub_label': 'with items',
             'who': 'core store · OUT hooks',
             'rows': [{'label': 'Blocks', 'metric': 'records'},
                      {'label': 'Empty blocks', 'metric': 'records_empty'},
                      {'label': 'Weak searches', 'metric': 'weak_searches'},
                      {'label': 'Hook denies', 'metric': 'denies'}]},
            {'step': '3', 'title': 'Signals', 'value_metric': 'signals', 'unit': 'signals',
             'who': 'core store + session stream',
             'rows': [{'label': 'From cards', 'metric': 'card_items'},
                      {'label': 'Weak searches', 'metric': 'weak_searches'},
                      {'label': 'Solved without a tool', 'metric': 'own_code'},
                      {'label': 'Hook denies', 'metric': 'denies'}]},
            {'step': '4', 'title': 'Decisions', 'value_report': 'counts.active',
             'unit': 'waiting',
             'who': 'one decisions engine',
             'rows': [{'label': 'Evidence: search journal',
                       'report_key': 'counts.by_source.search_journal'},
                      {'label': 'Evidence: card retros',
                       'report_key': 'counts.by_source.contributed'},
                      {'label': 'New: candidate · existing tool',
                       'report_pair': ['counts.new_create',
                                       'counts.new_improve_description']},
                      {'label': 'New: fix · remove',
                       'report_pair': ['counts.new_fix', 'counts.new_remove_merge']}]},
            {'step': '5', 'title': 'Settled', 'value_settle': 'all', 'unit': 'actions',
             'who': 'state file',
             'rows': [{'label': 'Done', 'settle_action': 'done'},
                      {'label': 'Accepted', 'settle_action': 'accept'},
                      {'label': 'Rejected', 'settle_action': 'reject'},
                      {'label': 'Later', 'settle_action': 'later'}]},
            {'step': '6', 'title': 'Tools changed', 'value_tool_done': 'all',
             'unit': 'tools',
             'who': 'settled done', 'rows': [
                {'label': 'Created', 'tool_done': 'create'},
                {'label': 'Existing tool changed', 'tool_done': 'improve_description'},
                {'label': 'Crash fixed', 'tool_done': 'fix'},
                {'label': 'Removed / merged', 'tool_done': 'remove_merge'}]},
         ]},
        # — 4a. when it runs: input per day, records by hour, three facts.
        {'type': 'timeseries', 'id': 'retro_input',
         'title': 'Retro input per day', 'info': 'previous 7 days faded',
         'compare': True, 'style': 'stack', 'place': {'w': 12, 'h': 8},
         'series': [{'label': 'Card retro records', 'metric': 'records', 'kind': 'neutral'},
                    {'label': 'Session signals (weak search, solved without a tool, hook deny)',
                     'metric': 'sessions_signals', 'kind': 'neutral3'}]},
        {'type': 'heatmap', 'id': 'retro_heat', 'source': 'retro', 'mode': 'records_h',
         'title': 'Card retro records by hour', 'place': {'w': 12, 'h': 9},
         'note': 'darker = more records'},
        {'type': 'facts', 'id': 'retro_facts', 'source': 'retro', 'place': {'w': 12, 'h': 3},
         'facts': [
            {'label': 'last record', 'meta_key': 'last_record_t', 'format': 'time_long'},
            {'label': 'records per card', 'num': 'records', 'den': 'cards_d', 'format': 'dec'},
            {'label': 'blocks were empty', 'num': 'records_empty', 'den': 'records',
             'format': 'pct'},
         ]},
        # — 4b. what came out.
        {'type': 'decisions_states', 'id': 'retro_out_states', 'source': 'retro',
         'title': 'Decisions by state', 'place': {'w': 12, 'h': 8}},
        {'type': 'settled_days', 'id': 'retro_settled', 'source': 'retro',
         'title': 'Settled per day', 'place': {'w': 12, 'h': 5}},
        {'type': 'tools_changed', 'id': 'retro_tools', 'source': 'retro',
         'title': 'Tools changed by the loop', 'place': {'w': 12, 'h': 6}},
        # — 5. decide now (the kit's one action block).
        {'type': 'decisions', 'id': 'retro_decide', 'source': 'retro',
         'title': 'Decide now', 'place': {'w': 12, 'h': 12}},
        # — 6a. what the cards report.
        {'type': 'timeseries', 'id': 'retro_card_kinds',
         'title': 'What the cards report, by kind per day', 'style': 'stack',
         'place': {'w': 6, 'h': 8},
         'series': [{'label': 'Searched, not found', 'metric': 'snf', 'kind': 'neutral3'},
                    {'label': 'Written by hand', 'metric': 'hand', 'kind': 'neutral2'},
                    {'label': 'Hook blocks', 'metric': 'hook_blocks', 'kind': 'failure'},
                    {'label': 'Time sinks', 'metric': 'sinks_n', 'kind': 'warning'},
                    {'label': 'Suggestions', 'metric': 'suggestions_n', 'kind': 'neutral4'}]},
        {'type': 'facts', 'id': 'retro_card_totals', 'source': 'retro',
         'title': 'Card items in this window', 'place': {'w': 6, 'h': 8},
         'facts': [
            {'label': 'helpers written by hand', 'metric': 'hand'},
            {'label': 'helpers marked reusable', 'metric': 'hand_reusable'},
            {'label': 'searches that found nothing', 'metric': 'snf'},
            {'label': 'suggestions (read the drawer below)', 'metric': 'suggestions_n'},
         ]},
        # — 6b. where agents lose time.
        {'type': 'hbars', 'id': 'retro_hooks', 'source': 'retro', 'items': 'hooks',
         'meta_items': 'hook_groups', 'title': 'Hook blocks the cards hit',
         'place': {'w': 6, 'h': 8}},
        {'type': 'timeseries', 'id': 'retro_sinks_day',
         'title': 'Time sinks: minutes per card per day', 'place': {'w': 6, 'h': 8},
         'series': [{'label': 'Minutes per card', 'num': 'sink_minutes', 'den': 'cards',
                     'kind': 'warning'}]},
        {'type': 'list', 'id': 'retro_suggestions', 'source': 'retro',
         'title': 'Suggestions', 'map': 'suggestions', 'key': 'text',
         'drawer': True, 'group': 'project', 'full': True, 'top': 200,
         'place': {'w': 6, 'h': 8}},
        {'type': 'list', 'id': 'retro_sinks', 'source': 'retro',
         'title': 'Time sinks', 'map': 'sinks', 'key': 'text',
         'drawer': True, 'group': 'project', 'full': True, 'top': 200,
         'place': {'w': 6, 'h': 8}},
     ]}


def tool_stats_retro_section_collect(run: StatsRun) -> None:
    """Collect the retro section's data and items into the run.

    Search: collect retro stats section, retro report buckets.
    """
    if run.hourly:
        run.data['retro'] = tool_stats_retro_collect(
            run.events, run.misses, run.journal, run.outcome_map, run.retro_records,
            since=run.since, until=run.now, recipes_path=run.recipes_path,
            root=run.root, aliases=run.aliases, show_queries=run.show_queries,
            bucket_key=run.bucket_key)[0]
        return
    run.data['retro'], run.items['retro'] = tool_stats_retro_collect(
        run.events, run.misses, run.journal, run.outcome_map, run.retro_records,
        since=run.since, until=run.now, recipes_path=run.recipes_path,
        root=run.root, aliases=run.aliases, show_queries=run.show_queries)

    def _finish(sections, project_keys, day_list):
        retro_section = next((s for s in sections if s.get('id') == 'retro'), None)
        if not retro_section:
            return
        retro_meta = (run.items.get('retro') or {}).get('meta') or {}
        retro_section['meta'] = {
            'last_record_t': float(retro_meta.get('last_record_t') or 0.0)}
        all_report = {}
        try:
            all_report = tool_stats_retro_decisions(
                run.events, run.root, run.now, run.retro_records,
                show_queries=run.show_queries)
        except Exception:  # noqa: BLE001 — a broken decisions build degrades the page, not the model
            all_report = {}
        retro_section['decisions'] = all_report
        scope_reports = {}
        buckets = (TOOL_STATS_LAYER_BUCKET, TOOL_STATS_LEGACY_BUCKET,
                   TOOL_STATS_EXTERNAL_BUCKET, TOOL_STATS_OTHER_BUCKET)
        for key in project_keys:
            if key in buckets or str(key).startswith('('):
                continue
            try:
                scope_reports[key] = tool_stats_retro_decisions(
                    run.events, run.root, run.now, run.retro_records,
                    scope='project', project=key, show_queries=run.show_queries)
            except Exception:  # noqa: BLE001 — one scope failure leaves its report absent
                continue
        retro_section['decisions_by_scope'] = scope_reports

    run.finishers.append(_finish)
