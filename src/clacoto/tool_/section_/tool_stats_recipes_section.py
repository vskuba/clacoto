"""Definition and collection of the recipes report section.

Search: recipes stats section definition and collection.
Documentation: stats_section
"""
from clacoto.tool_.section_.tool_stats_section import StatsRun, _TILE_PLACE
from clacoto.tool_.tool_stats_recipes import tool_stats_recipes_collect


def tool_stats_recipes_section_define(show_queries: bool) -> dict:
    """Return the recipes section definition.

    Search: recipes stats section definition, recipes report widgets.
    """
    # The redesign (dashboard-ux, owner 20.12): the page answers "which chains of tools are
    # assembled and run, and are they followed?" — five tiles, the recipe-loop pipeline, the
    # decide-now list, the assembled chains and the per-day compare. The saved-recipes block
    # left until bug 6 is fixed (the records it showed were outcome memory); the raw exec log
    # is a drawer under the candidates.
    return {'id': 'recipes', 'title': 'Recipes', 'group': 'Usage', 'order': 4,
     'description': 'Which chains run, which wait to be saved, which are followed',
     'loop': {'steps': [{'n': '2', 'label': 'Search, multi-step'},
                        {'n': '10', 'label': 'Found next time'}],
              'parts': [{'label': 'search', 'kind': 'core'},
                        {'label': 'recipes', 'kind': 'core'}]},
     'no_area_titles': True,
     'layout': {'kind': 'chart-left-stack-right', 'above': ['after_r', 'decide'],
                'left': 'assembled_table', 'right': ['chains_day'],
                'below': ['exec_list']},
     'widgets': [
        {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'mode': 'tiles', 'area': 'kpis',
         'place': {'h': 2, 'fit': True},
         'head': {'warn': 'Chains run every day, {cand} wait to be saved',
                  'good': 'The chains that repeat are the chains you saved'},
         'sentence': {'any': '{top_chain} runs {top_days} days of the window; '
                             '{saved} recipes are saved, {cand} candidates wait.'}},
        # (f)2 — five tiles: volume (`flat`), the waiting candidates (amber above zero — the
        # rule is never red: a candidate is work, not a fault), the saved stores, what search
        # assembles (`flat`), and the followed rate (amber under half, honest “too few”).
        # Item 4/Recipes: 609 is chain EXECUTIONS, 292 are distinct chains — the label
        # names the count ("Chain runs"), not a number of chains.
        {'type': 'kpi', 'id': 'exec_total', 'label': 'Chain runs', 'place': _TILE_PLACE,
         'metric': 'exec_total', 'state': 'flat', 'sub_agg': 'exec_distinct',
         'sub_word': 'distinct chains', 'spark_metric': 'exec_total', 'goto': 'chains_day',
         'go': 'Chains per day ↓'},
        {'type': 'kpi', 'id': 'candidates', 'label': 'Repeated, not saved', 'place': _TILE_PLACE,
         'agg': 'candidates', 'items': 'executed', 'invert': True,
         'goto': 'decide',
         'go': 'Decide now ↓'},
        {'type': 'kpi', 'id': 'total', 'label': 'Saved recipes', 'place': _TILE_PLACE,
         'metric': 'total', 'goto': 'decide',
         'go': 'Decide now ↓'},
        {'type': 'kpi', 'id': 'assembled', 'label': 'Assembled by search', 'place': _TILE_PLACE,
         'metric': 'assembled', 'state': 'flat', 'state_word': 'LOW', 'goto': 'assembled_table',
         'go': 'Assembled chains ↓'},
        {'type': 'kpi', 'id': 'exec_followed', 'label': 'Run as assembled', 'place': _TILE_PLACE,
         'num': 'exec_followed', 'den': 'assembled', 'format': 'pct',
         'goto': 'assembled_table',
         'go': 'Assembled chains ↓'},
        {'type': 'flags', 'id': 'flags', 'bare': True, 'title': 'Recipe flags',
         'rules': [
            {'id': 'waiting', 'page': 'recipes', 'page_label': 'Recipes',
             'short': 'chains to save', 'tile': 'candidates',
             'source': 'recipes',
             'text': '{t} repeated chains wait, {saved} saved',
             'clear': 'No repeated chain waits (saved {saved})'}]},
        # (f)3 — the recipe loop as six stages: the runs the Tools page counts, the chains cut
        # from them, what repeats, what is SAVED (the broken arrow of the design stands here),
        # what search offers again, and whether it is followed.
        {'type': 'pipeline', 'id': 'after_r', 'title': 'From repeated runs to a recipe the search offers',
         'cols': 6, 'place': {'h': 7, 'fit': True},
         'stages': [
            {'step': '1', 'title': 'Runs', 'value': {'metric': 'runs', 'source': 'tools'},
             'who': 'the Tools page counts them', 'goto': 'tools'},
            {'step': '2', 'title': 'Chains', 'value': {'metric': 'exec_total'},
             'unit': '{distinct} distinct',
             'rows': [{'label': 'after a chain search', 'metric': 'exec_followed'}],
             'who': '2+ tools within 10 min'},
            {'step': '3', 'title': 'Repeated ≥ 3×', 'value': {'agg': 'candidates'},
             'rows': [{'label': 'steps resolve', 'agg': 'cand_resolve'},
                      {'label': 'need manual refs', 'agg': 'cand_manual'}],
             'who': 'the search does not assemble them'},
            {'step': '4', 'title': 'Saved', 'value': {'metric': 'total'},
             'mirrors': 'total', 'who': 'the project outcome stores'},
            {'step': '5', 'title': 'Offered by search', 'value': {'metric': 'assembled'},
             'rows': [{'label': 'matched a recipe', 'agg': 'chains_saved'}],
             'who': 'chains the search assembles'},
            {'step': '6', 'title': 'Followed',
             'value': {'num': 'exec_followed', 'of': 'assembled', 'of_word': 'assembled'},
             'mirrors': 'exec_followed', 'who': 'a matching chain ran after the search'}],
         'note': {'when': 'mirrors_warn', 'lead': 'Candidates wait, nothing is saved.',
                  'text': '{manual} of {cand} need manual refs; the biggest chain looks like '
                          'a scheduled loop and ends in a failing tool.'}},
        # (f)4 — decide now: the candidates as the design's ranked list — the weight bar
        # normalised to the top row, the chain strip, the phrases behind it, the computed tags
        # (resolve / manual / scheduled loop / a step failing on Tools), Save / Not needed
        # through the hook-checked action, and the chips that filter. Scheduled loops group apart
        # (lead decision 1: they are not a person's repeated work).
        {'type': 'candidates', 'id': 'decide', 'title': 'Decide now: chains to save',
         'items': 'executed', 'cap': 10, 'decide': True, 'place': {'h': 12, 'fit': True},
         'chips': [{'key': '', 'label': 'All'},
                   {'key': 'resolve', 'label': 'Steps resolve'},
                   {'key': 'manual', 'label': 'Needs manual refs'},
                   {'key': 'loop', 'label': 'Looks scheduled'}],
         'note': 'Save writes a trusted outcome record with resolved steps; a candidate that '
                 'needs refs routes to Retro (a step is no tool yet). Scheduled loops run on '
                 'their own: they wait in their own group, never counted as your chains.'},
        # (f)5a — the assembled chains: this window grouped first, the previous faded under it;
        # the per-step marks (✓ confident / ? weak / ✕ a hook or a wrong tool), the confident
        # count, and the per-chain run_after (model 30: the executed map answers a chain's own
        # follow-through, not only the window total).
        {'type': 'assembled', 'id': 'assembled_table', 'title': 'Chains the search assembled',
         'items': 'chains', 'cap': 12,
         'info': 'per step: ✓ confident · ? weak or unknown · ✕ a hook or no word shared',
         'groups': [{'key': 'cur', 'title': 'This window'},
                    {'key': 'prev', 'title': 'Previous window', 'top': 3, 'quiet': True}],
         'empty': 'the search assembled no multi-step chain this window',
         'place': {'h': 9, 'fit': True}},
        # (f)5b — chains per day: the busiest chain apart (the loop shape), the rest grey, the
        # previous window faded, the assembled marker above; the totals say how much ONE loop is.
        {'type': 'timeseries', 'id': 'chains_day', 'title': 'Chains per day',
         'compare': True, 'style': 'stack', 'cap': 60,
         'marker': {'metric': 'assembled', 'label': 'assembled by search'},
         'split': 'exec_top_chain',
         'series': [{'label': '{top}', 'split': 'exec_top_chain', 'kind': 'warning'},
                    {'label': 'Other chains', 'rest': True, 'kind': 'neutralbar'}],
         'totals': [{'label': 'Chains', 'metric': 'exec_total', 'delta': 'pct'},
                    {'label': 'Without the top', 'metric': 'exec_total', 'minus_split': True},
                    {'label': 'Assembled', 'metric': 'assembled', 'delta': 'pct'}]},
        # The long tail (45-step chains included) into a drawer under the candidates — the rows
        # stay the same console lines the page always had.
        {'type': 'execlog', 'id': 'exec_list', 'title': 'Chains actually executed',
         'items': 'executed', 'top': 40, 'drawer': True},
    ]}


def tool_stats_recipes_section_collect(run: StatsRun) -> None:
    """Collect the recipes section's data and items into the run.

    Search: collect recipes stats section, recipes report buckets.
    """
    if run.hourly:
        run.data['recipes'] = tool_stats_recipes_collect(
            run.events, run.recipes, run.root, run.now, run.show_queries,
            journal=run.journal, catalog=run.catalog, origin=run.origin,
            bucket_key=run.bucket_key)[0]
        return
    run.data['recipes'], run.items['recipes'] = tool_stats_recipes_collect(
        run.events, run.recipes, run.root, run.now, run.show_queries,
        journal=run.journal, catalog=run.catalog, origin=run.origin)
