"""Definition and collection of the tools report section.

Search: tools stats section definition and collection.
Documentation: stats_section
"""
from clacoto.tool_.section_.tool_stats_section import StatsRun, _TILE_PLACE
from clacoto.tool_.section_.tool_stats_section import (TOOL_STATS_ORIGIN_LABELS,
                                                         TOOL_STATS_TOOL_FAIL_RULES)
from clacoto.tool_.section_.tool_stats_section_rows import _tool_stats_is_hook
from clacoto.tool_.tool_crash import TOOL_CRASH_TEXT_MAX, tool_crash_cause, tool_crash_mask
from clacoto.tool_.tool_stats_base import (_tool_stats_event_project,
                                           _tool_stats_event_worktree, _tool_stats_tool_label)
from clacoto.tool_.tool_stats_changes import tool_stats_changes_collect
from clacoto.tool_.tool_usage import tool_usage_is_crash, tool_usage_name_key

# How many crashes a tool's meta keeps: the newest ones, in the model window.
TOOL_STATS_TOOLS_CRASHES_MAX = 50


def tool_stats_tools_section_define(show_queries: bool) -> dict:
    """Return the tools section definition.

    Search: tools stats section definition, tools report widgets.
    """
    # The redesign (dashboard-ux, owner 20.12): the page answers "what runs, what fails, what is
    # new or updated?" — a verdict line, six state-carrying tiles, the failing-tools table, the
    # load chart, the change roster and the use bands. The retired KPI row, the origin bar, the
    # top-failures bars and the CHARTS/DETAIL labels are gone (§3 of the design).
    return {'id': 'tools', 'title': 'Tools', 'group': 'Usage', 'order': 2,
     'description': 'What runs, what fails, what is new or changed',
     'loop': {'steps': [{'n': '9', 'label': 'The dashboard shows it'},
                        {'n': '10', 'label': 'Found next time'}],
              'parts': [{'label': 'project tools', 'kind': 'project'},
                        {'label': 'universal tools', 'kind': 'layer'},
                        {'label': 'plugin tools', 'kind': 'plugin'}]},
     'no_area_titles': True,
     'layout': {'kind': 'chart-left-stack-right', 'left': 'failtable',
                'right': ['runs_day', 'fail_tools'],
                'below': ['changes', 'usebands', 'tools_table', 'core_hooks']},
     'widgets': [
        # The verdict line reads the SECTION's own tiles (mode 'tiles'): the pills count tile
        # states, the head names the failing tools and the fresh ones, the sentence the worst
        # tool — taken from the bare `flags` rule list the page shares with the Overview flag.
        {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'mode': 'tiles', 'area': 'kpis',
         'place': {'h': 2, 'fit': True},
         'head': {'bad': '{red_word} fail, {new} new tools to look at',
                  'warn': '{amber_word} need a look, {new} new tools this week',
                  'good': 'No tool fails · {new} new, {updated} updated'},
         'sentence': {'any': '{worst} failed {w_fail} of {w_runs} runs ({w_pct} %). '
                             '{new} tools were born and {updated} changed this week.'}},
        # (f)2 — six tiles. Two are health tiles (the failing share, the failing tools);
        # two report news (`info`, "● REVIEW", never red — a born tool is not a fault);
        # `Tools in use` is `flat` (idle is never a problem — the rule unused ≠ delete); the run
        # time tile states itself by the p95 trend rule (amber when the p95 doubles).
        {'type': 'kpi', 'id': 't_fails', 'label': 'Tool runs failing', 'place': _TILE_PLACE,
         'num': 'failures', 'den': 'runs', 'format': 'pct', 'invert': True,
         'spark': {'num': 'failures', 'den': 'runs'},
         'goto': 'failtable', 'go': 'Failing tools ↓'},
        {'type': 'kpi', 'id': 't_fail_tools', 'label': 'Failing tools', 'place': _TILE_PLACE,
         'agg': 'fail_tools', 'items': 'tools', 'invert': True,
         'goto': 'failtable', 'go': 'Failing tools ↓'},
        {'type': 'kpi', 'id': 't_new', 'label': 'New tools', 'place': _TILE_PLACE,
         'agg': 'changes', 'kind': 'new', 'state': 'info', 'goto': 'changes',
         'go': 'New and updated ↓'},
        {'type': 'kpi', 'id': 't_updated', 'label': 'Updated tools', 'place': _TILE_PLACE,
         'agg': 'changes', 'kind': 'updated', 'state': 'info', 'goto': 'changes',
         'go': 'New and updated ↓'},
        {'type': 'kpi', 'id': 't_use', 'label': 'Tools in use', 'place': _TILE_PLACE,
         'agg': 'use_bands', 'state': 'flat', 'state_word': '✓ OK', 'goto': 'tools_table',
         'go': 'All tools ↓'},
        # Item 8: the value is the MEDIAN over measured runs only (sec > 0); the label and
        # note say so, and `scope` carries the measured/total counts for the renderer.
        {'type': 'kpi', 'id': 't_time', 'label': 'Run time (median, measured)',
         'place': _TILE_PLACE,
         'stat': 'median', 'format': 'sec', 'sub_stat': 'p95', 'unit_word': 'median',
         'note': 'median and p95 over measured runs (sec > 0)',
         'scope': {'num': 'measured_runs', 'den': 'runs'},
         'goto': 'tools_table',
         'go': 'All tools ↓'},
        # The bare rule list (model 30): no card, but the verdict, the tile of failing tools
        # and the sidebar dot all read it — and the rules ARE `TOOL_STATS_TOOL_FAIL_RULES`,
        # the same numbers the failtable groups by and the Overview flag checks.
        {'type': 'flags', 'id': 'flags', 'bare': True, 'title': 'Tool flags',
         'rules': [
            {'id': 'failing_tool', 'page': 'tools', 'page_label': 'Tools',
             'short': 'a failing tool', 'check': 'failing_tool',
             'source': 'tools', 'items': 'tools', 'runs': 0, 'fails': 1,
             'red_runs': TOOL_STATS_TOOL_FAIL_RULES['red_runs'],
             'red_share': TOOL_STATS_TOOL_FAIL_RULES['red_share'],
             'red_mult': TOOL_STATS_TOOL_FAIL_RULES['red_mult'],
             'amber_share': TOOL_STATS_TOOL_FAIL_RULES['amber_share'],
             'text': '{name} failed {t} of {d} runs ({p} %)',
             'was': ' — was {wt} of {wd} ({wp} %)',
             'clear': 'No tool fails over {amber_share} % of its runs'}]},
        # (f)3a — the failing tools: groups by the ONE rule, a 14-day sparkline with the failed
        # part in red, state tags computed from the per-day map (never typed): "n of n failed on
        # <day>", "one day · <day>", "new failures", "in chain …" (a step of a Recipes candidate).
        # A row opens its failed runs; where the model carries `faillog`, the last error line
        # reads under the day (the Tests page shape).
        {'type': 'failtable', 'id': 'failtable', 'title': 'Failing tools', 'items': 'tools',
         'rules': TOOL_STATS_TOOL_FAIL_RULES, 'days': 14,
         'info': 'crash runs (70 / signal / declared crash code) · (previous) · bars = 14 days, crashes in red',
         'empty': 'no tool fails in this window', 'place': {'h': 9, 'fit': True}},
        # (f)3b — the load: stacked by origin, the previous window faded, failed runs a red
        # marker above the bars; the totals line answers runs, the universal share, the plugin
        # share; under it the failed runs by tool as neutral hbars (top five, the rest folded).
        {'type': 'timeseries', 'id': 'runs_day', 'title': 'Tool runs per day',
         'compare': True, 'style': 'stack', 'cap': 60,
         'info': 'previous window faded · the red tick is failed runs',
         'marker': {'metric': 'failures', 'label': 'failed', 'kind': 'failure'},
         'series': [{'label': 'Project tools', 'metric': 'project_runs', 'kind': 'neutral'},
                    {'label': TOOL_STATS_ORIGIN_LABELS['layer'] + ' tools',
                     'metric': 'layer_runs', 'kind': 'neutral3'},
                    {'label': 'Plugin tools', 'metric': 'extension_runs', 'kind': 'neutral4'},
                    {'label': 'Package tools', 'metric': 'package_runs', 'kind': 'neutral2'}],
         'totals': [{'label': 'Runs', 'metric': 'runs', 'delta': 'pct'},
                    {'label': TOOL_STATS_ORIGIN_LABELS['layer'] + ' share',
                     'num': 'layer_runs', 'den': 'runs', 'format': 'pct', 'delta': 'pp'},
                    {'label': 'Plugin share', 'num': 'extension_runs', 'den': 'runs',
                     'format': 'pct', 'delta': 'pp'}]},
        {'type': 'bar', 'id': 'fail_tools', 'title': 'Failed runs by tool', 'items': 'tools',
         'value': 1, 'top': 5, 'style': 'hbars', 'kind': 'failure',
         'other': '{n} other tools', 'empty': 'no failed runs in this window'},
        # (f)4 — the change roster (owner 19.12 + the redesign): the legend with counts IS the
        # filter; two small per-day charts (born, changed — stacked by WHERE the file lives,
        # the previous window faded); the roster grouped New / Updated, bulk commits folded into
        # one row (the tool meta `cids` answer a commit's tool set), repos and tags computed.
        {'type': 'changes', 'id': 'changes', 'title': 'New and updated tools', 'items': 'tools',
         'info': 'from git: a tool file\'s first commit and its commits in the window · '
                 'first run where git has no history',
         'legend': [{'key': 'all', 'label': 'All changes', 'sub': 'tools born or changed'},
                    {'key': 'new', 'label': 'New', 'kind': 'success', 'parts': 'origin'},
                    {'key': 'updated', 'label': 'Updated', 'kind': 'neutral2',
                     'parts': 'where'},
                    {'key': 'norun', 'label': 'New, not run yet', 'kind': 'warning',
                     'sub': 'born, no runs this week'},
                    {'key': 'failing', 'label': 'Changed and failing', 'kind': 'failure'}],
         'charts': [{'title': 'Born per day', 'date': 'added', 'else': 'run_first',
                     'stack': 'origin', 'compare': True},
                    {'title': 'Changed per day', 'dates': 'commits', 'stack': 'where',
                     'compare': True}],
         'roster': {'groups': [{'key': 'new', 'title': 'New', 'order': 'newest', 'show': 8},
                               {'key': 'updated', 'title': 'Updated', 'order': 'commits',
                                'show': 6, 'bulk': True}],
                    'bulk_min': 20,
                    'columns': [{'label': 'Tool', 'key': 'tool'},
                                {'label': 'Where', 'key': 'origin',
                                 'labels': TOOL_STATS_ORIGIN_LABELS},
                                {'label': 'Repo', 'key': 'repo'},
                                {'label': 'Born', 'key': 'added', 'format': 'date'},
                                {'label': 'Last change', 'key': 'last', 'format': 'date'},
                                {'label': 'Commits', 'key': 'nc', 'phone_hide': True},
                                {'label': 'Runs', 'key': 'value'},
                                {'label': 'Failed', 'key': 'fails'},
                                {'label': '', 'key': 'tags'}]},
         'note': 'Previous week\'s “new” bars are first runs (the journal starts {first}), '
                 'not births.', 'place': {'h': 14, 'fit': True}},
        # (f)5 — the reference: use bands first (neutral greys, never red — the header note is
        # the owner's rule), then the roster table the page always had, with the new Use column.
        {'type': 'usebands', 'id': 'usebands', 'title': 'Use bands', 'items': 'tools',
         'note': 'rarely used is fine — unused ≠ delete',
         'bands': [{'min_days': 6, 'label': 'Every day (6–7 of 7 days)'},
                   {'min_days': 3, 'label': 'Most days (3–5)'},
                   {'min_days': 1, 'label': 'Rare (1–2 days)'},
                   {'label': 'Not run this week'}],
         'place': {'h': 5, 'fit': True}},
        {'type': 'table', 'id': 'tools_table', 'title': 'All tools', 'items': 'tools',
         'cap': 50, 'filter': True,
         'tabs': {'key': 'origin', 'all': 'All tools', 'order': ['layer', 'project', 'extension', 'package'],
                  'labels': TOOL_STATS_ORIGIN_LABELS},
         'columns': [{'label': 'Tool', 'key': 'key'},
                     {'label': 'Origin', 'key': 'origin', 'labels': TOOL_STATS_ORIGIN_LABELS},
                     {'label': 'Runs', 'key': 0, 'prev': True},
                     {'label': 'Failures (crashes)', 'key': 1},
                     {'label': 'Non-zero exits', 'key': 2},
                     {'label': 'Median sec (measured)', 'stat': 'median', 'format': 'sec'},
                     {'label': 'Use', 'use': True}]},
        # Owner 20.12 (data bug 5): the core hooks — hook machinery, not tools — stand collapsed
        # UNDER the roster, out of every tool count and rate on this page (lead decision 4).
        {'type': 'table', 'id': 'core_hooks', 'title': 'Core hooks', 'items': 'hooks_run',
         'cap': 10, 'collapsed': True,
         'note': 'Hook machinery: runs apart, never counted among the tools.',
         'columns': [{'label': 'Module', 'key': 'key'},
                     {'label': 'Origin', 'key': 'origin', 'labels': TOOL_STATS_ORIGIN_LABELS},
                     {'label': 'Runs', 'key': 0}, {'label': 'Failures (crashes)', 'key': 1},
                     {'label': 'Non-zero exits', 'key': 2}]},
    ]}


def tool_stats_tools_section_collect(run: StatsRun) -> None:
    """Collect the tools section's data and items into the run.

    Search: collect tools stats section, tools report buckets.
    """
    if run.hourly:
        return
    tools_store = run.items['tools'].setdefault('tools', {})
    tool_stats_changes_collect(tools_store, run.since, run.now, run.run_cwds,
                               roster=run.roster)
    for key, meta in tools_store.items():
        if meta.get('never_run'):          # a roster row labels like a run row, minus the run
            label = _tool_stats_tool_label(key)
            if label != key:
                meta['short'] = label
    _tool_stats_tools_crashes(tools_store, run)

    def _finish(sections, project_keys, day_list):
        _tool_stats_use_meta(run.data.get('tools') or {}, run.items.get('tools') or {},
                             day_list)

    run.finishers.append(_finish)


def _tool_stats_tools_crashes(tools_store: dict, run: StatsRun) -> None:
    """The `crashes` list of every tool meta: exactly the runs the buckets count as failures.

    Search: tool crashes in report meta, failures with error text, crash list per tool

    The same rule and the same exclusions as the day buckets (`tool_stats_section_rows`):
    `tool_usage_is_crash` with the tool's declared crash codes, hook machinery apart, the
    event's project by `_tool_stats_event_project` (the SAME label the bucket uses), and
    only events in the model window. Newest first, at most
    `TOOL_STATS_TOOLS_CRASHES_MAX`. Each row carries `cause` (the shared run-end text), and
    `args` when the failing event kept them; a row from a linked worktree also carries
    `worktree` (the copy name). An old event without an `error` field keeps `error: null`;
    a tool without crashes gets no `crashes` key at all. This runs only on the day pass
    (`tool_stats_tools_section_collect` returns early for the hourly pass, which shares
    `items`), so a recent crash is not listed twice.
    """
    by_tool: dict = {}
    for index, event in enumerate(run.events or []):
        if str(event.get('kind') or '') != 'run':
            continue
        try:
            at = float(event.get('t') or 0)
        except (TypeError, ValueError):
            continue
        if at < float(run.since or 0):
            continue
        key = tool_usage_name_key(str(event.get('name') or ''))
        if not key or _tool_stats_is_hook(key):
            continue
        try:
            rc = event.get('rc', 0) or 0
        except Exception:  # noqa: BLE001 — a junk rc is a non-crash, like the buckets' `or 0`
            rc = 0
        crash_codes = (run.exit_crash_codes or {}).get(key, ())
        if not tool_usage_is_crash(rc, crash_codes):
            continue
        project = _tool_stats_event_project(event, run.recipes_path, run.root, run.aliases)
        if project is None:
            continue
        try:
            sec = float(event.get('sec')) if event.get('sec') else None
        except (TypeError, ValueError):
            sec = None
        if not sec:
            sec = None
        error = event.get('error')
        error = ({'type': str(error.get('type') or ''), 'text': str(error.get('text') or ''),
                  'where': str(error.get('where') or '')}
                 if isinstance(error, dict) else None)
        row = {'at': int(at), 'sec': sec, 'rc': rc, 'project': project, 'error': error,
               'cause': tool_crash_cause(rc, error, crash_codes)['text'], '_i': index}
        if 'args' in event:
            row['args'] = tool_crash_mask(str(event.get('args') or ''))[:TOOL_CRASH_TEXT_MAX]
        worktree = _tool_stats_event_worktree(event, run.recipes_path)
        if worktree:
            row['worktree'] = worktree
        by_tool.setdefault(key, []).append(row)
    for key, rows in by_tool.items():
        rows.sort(key=lambda row: (row['at'], row['_i']), reverse=True)
        for row in rows:
            row.pop('_i', None)
        tools_store.setdefault(key, {})['crashes'] = rows[:TOOL_STATS_TOOLS_CRASHES_MAX]


def _tool_stats_use_meta(tools_data: dict, tools_items: dict, days: list) -> None:
    """Per-tool use days and band over the collected day window, beside the daily run rows.

    Search: per-tool use metadata, use band, tool run days.

    The dashboard computes the selected-interval split from the same day×tool rows; this meta
    states the whole collection window's answer (the same band thresholds: >=6 daily, >=3 most,
    >=1 rare, 0 idle) for rows and exports that do not walk the buckets.
    """
    metas = (tools_items or {}).get('tools') or {}
    if not metas:
        return
    per_tool: dict = {}
    for day in days:
        if 'T' in str(day):
            continue
        for bucket in ((tools_data or {}).get(day) or {}).values():
            for key, row in (bucket.get('tools') or {}).items():
                runs = row[0] if isinstance(row, (list, tuple)) else row
                if runs:
                    per_tool.setdefault(key, set()).add(day)      # two projects on one day are one day
    for key, meta in metas.items():
        used_days = sorted(per_tool.get(key) or ())
        n = len(used_days)
        band = 'daily' if n >= 6 else 'most' if n >= 3 else 'rare' if n >= 1 else 'idle'
        meta['use'] = n
        meta['use_days'] = n
        meta['use_band'] = band
        meta['use_day_keys'] = used_days
        meta['last_run_day'] = used_days[-1] if used_days else ''
