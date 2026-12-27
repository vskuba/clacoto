"""Definition and collection of the events report section.

Search: events stats section definition and collection.
Documentation: stats_section
"""
from clacoto.tool_.section_.tool_stats_section import StatsRun, _TILE_PLACE
from clacoto.event_.event_page import event_page_collect


def tool_stats_events_section_define(show_queries: bool) -> dict:
    """Return the events section definition.

    Search: events stats section definition, events report widgets.
    """

    return {'id': 'events', 'title': 'Events', 'group': 'Quality', 'order': 7,
     'description': 'What happened to the machine and the project',
     'no_area_titles': True,
     'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['events_day'],
                'below': ['events_list', 'events_notes']},
     'widgets': [
        {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
         'place': {'h': 2, 'fit': True}},
        {'type': 'kpi', 'id': 'events_all', 'label': 'Events in window',
         'place': _TILE_PLACE, 'metric': 'events'},
        {'type': 'kpi', 'id': 'events_bad_all', 'label': 'Bad events',
         'place': _TILE_PLACE, 'metric': 'events_bad', 'invert': True},
        {'type': 'flags', 'id': 'flags', 'title': 'Needs attention', 'clear': 'All clear',
         'rules': [
            {'id': 'bad_events', 'tile': 'events_bad_all', 'page': 'events',
             'page_label': 'Events', 'short': 'bad events', 'num': 'events_bad',
             'den': 'events',
             'text': '{t} of {d} events were bad ({p} %)',
             'clear': 'No bad events this window'}]},
        {'type': 'timeseries', 'id': 'events_day', 'title': 'Events per day by area',
         'compare': True, 'style': 'stack', 'cap': 60,
         'series': [{'label': 'Tests', 'metric': 'area_Tests', 'kind': 'neutral'},
                    {'label': 'Memory', 'metric': 'area_Memory', 'kind': 'failure'},
                    {'label': 'Disk', 'metric': 'area_Disk', 'kind': 'warning'},
                    {'label': 'Services', 'metric': 'area_Services', 'kind': 'neutral3'},
                    {'label': 'Releases', 'metric': 'area_Releases', 'kind': 'neutral4'},
                    {'label': 'Settings', 'metric': 'area_Settings', 'kind': 'neutral5'}],
         'totals': [{'label': 'Events', 'metric': 'events', 'delta': 'pct'},
                    {'label': 'Bad', 'metric': 'events_bad', 'delta': 'pct'}]},
        {'type': 'list', 'id': 'events_list', 'title': 'Events', 'map': 'events',
         'key': 'title', 'value': 'detail', 'drawer': True, 'group': 'project',
         'full': True, 'top': 200},
        {'type': 'list', 'id': 'events_notes', 'title': 'How to read this', 'lines': [
            'Areas: Tests, Memory, Disk, Services, Releases, Settings. Levels: bad (killed '
            'process, failed service, rollback, home write), warn (disk trouble, scheduled '
            'restart), info (release done, setting changed, a deliberate probe)',
            'Machine facts are synced once into the journal (machine.oom, machine.service, '
            'machine.disk) with a deterministic key; the cursor is the end of the read '
            'interval and the section reads the journal alone. No journalctl means silently '
            'nothing. A machine event names a process name, never a command line; a test '
            'run, a probe or a layer service lands in the layer bucket, the rest in (host)',
            'Source: the unified event journal (tests.home_write, deploy.release, setting.set, '
            'machine.disk, machine.oom, machine.service); live events only']},
     ]}


def tool_stats_events_section_collect(run: StatsRun) -> None:
    """Collect the events section's data and items into the run.

    Search: collect events stats section, events report buckets.
    """
    if run.hourly:
        event_page_collect(run.journal, run.data['events'],
                           run.items['events'], bucket_key=run.bucket_key,
                           closings=run.closings)
        return
    event_page_collect(run.journal, run.data['events'], run.items['events'],
                       closings=run.closings)
