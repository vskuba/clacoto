"""Definition and collection of the lekalo14 report section.

Search: lekalo14 stats section definition and collection.
Documentation: tool_stats_sections
"""
from clacoto.tool_.section.tool_stats_section import StatsRun
from clacoto.tool_.tool_stats_lekalo14 import tool_stats_lekalo14_collect


def tool_stats_section_lekalo14_define(show_queries: bool) -> dict:
    """Return the lekalo14 section definition.

    Search: lekalo14 stats section definition, lekalo14 report widgets.
    """

    return {'id': 'lekalo14', 'title': 'lekalo14', 'group': 'Quality', 'order': 5,
     'description': 'The pattern check: its runs and what it found',
     'no_area_titles': True,
     'layout': {'kind': 'chart-left-stack-right', 'left': 'runs_day', 'right': ['runs_list']},
     'widgets': [
        {'type': 'timeseries', 'id': 'runs_day', 'title': 'Runs per day', 'compare': True,
         'style': 'stack', 'cap': 60,
         'series': [{'label': 'Runs', 'metric': 'runs', 'kind': 'neutral'},
                    {'label': 'Failed', 'metric': 'failed', 'kind': 'failure'}],
         'totals': [{'label': 'Errors', 'metric': 'errors', 'delta': 'pct'}]},
        {'type': 'list', 'id': 'runs_list', 'title': 'Runs', 'map': 'runs', 'key': 'project',
         'value': 'errors', 'group': 'project', 'full': True, 'top': 200}]}


def tool_stats_section_lekalo14_collect(run: StatsRun) -> None:
    """Collect the lekalo14 section's data and items into the run.

    Search: collect lekalo14 stats section, lekalo14 report buckets.
    """
    if run.hourly:
        tool_stats_lekalo14_collect(run.journal, run.data['lekalo14'],
                                    run.items['lekalo14'], bucket_key=run.bucket_key)
        return
    tool_stats_lekalo14_collect(run.journal, run.data['lekalo14'], run.items['lekalo14'])
