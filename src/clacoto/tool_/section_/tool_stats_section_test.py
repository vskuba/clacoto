"""Synthetic proof of the section plugin shape: small made-up inputs through every section.

Search: stats section plugin test, synthetic section inputs, section list order test.
Documentation: stats_section
"""
import time

import clacoto_tools.path  # noqa: F401 — lays out the layers from this checkout
from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.section_.tool_stats_section import StatsRun
from clacoto.tool_.section_.tool_stats_section_order import TOOL_STATS_SECTIONS
from clacoto.tool_.section_.tool_stats_section_rows import (_tool_stats_is_hook,
                                                            tool_stats_section_rows)
import clacoto.tool_.tool_stats as stats

NOW = tool_stable_test_clock_now()

NOON = 1735732800.0    # one moment of one day: the events of the journal stand around it
T0 = 1_700_000_000.0   # a fixed moment for the deploy fixed_t test


def test_is_hook_reads_the_kind_from_the_record_not_the_name():
    """A hook is known by its record, not by a `gate` in its address: the new stem counts,
    a show hook does not, and last month's journal addresses keep counting too."""
    assert _tool_stats_is_hook('claude_hook.claude_hook_deploy') is True
    assert _tool_stats_is_hook('claude_hook.claude_hook_tool_shadow') is True
    assert _tool_stats_is_hook('claude_hook.claude_hook_tool_usage') is False
    assert _tool_stats_is_hook('claude_hook.claude_hook_recipe_show') is False
    assert _tool_stats_is_hook('tool_.tool_stats') is False


def test_is_hook_still_counts_old_journal_addresses():
    """The journals of the last months carry the old `gate` folder and the old stem; the
    statistics must keep counting those runs as hooks, exactly as before the rename."""
    assert _tool_stats_is_hook('claude_hook.gate.claude_hook_gate_deploy') is True
    assert _tool_stats_is_hook('claude_hook.gate.claude_hook_tool_shadow') is True
    assert _tool_stats_is_hook('claude_hook.gate.claude_gate_find_first') is True
    assert _tool_stats_is_hook('claude_toy.gate.claude_toy_gate_waiter') is True


def test_section_definitions_match_list_order():
    """The base builds section definitions in TOOL_STATS_SECTIONS order, ids included."""
    sections = stats._tool_stats_sections(show_queries=True)
    assert [section['id'] for section in sections] == TOOL_STATS_SECTIONS
    assert all(section.get('widgets') for section in sections)


def test_day_pass_touches_every_section(tmp_path, monkeypatch):
    """One synthetic window fills overview, tools, search, retro, clacoto, hooks and deploy."""
    monkeypatch.setattr(stats, 'tool_stats_time_collect', lambda **kw: {})
    run = _make_run(str(tmp_path / 'probe'))
    _collect_all(run)
    day = time.strftime('%Y-%m-%d', time.localtime(NOW - 3600))
    for sid in ('overview', 'tools', 'search', 'recipes', 'retro', 'clacoto',
                'hooks', 'deploy'):
        assert day in run.data[sid], sid
    for sid in ('time', 'code_lint', 'lekalo14', 'events'):
        assert run.data[sid] == {}, sid  # the synthetic inputs carry no rows for them
    overview = _day_buckets(run.data['overview'])[0]
    assert overview['runs'] == 2 and overview['failures'] == 1
    assert overview['searches'] == 2 and overview['searches_zero'] == 1
    assert any('probe_.own_tool' in bucket.get('tools', {})
               for bucket in _day_buckets(run.data['tools']))
    assert any(bucket.get('finds') == 2 for bucket in _day_buckets(run.data['search']))
    assert any(bucket.get('hook_fires') == 1 for bucket in _day_buckets(run.data['hooks']))
    assert any(bucket.get('runs') == 1 for bucket in _day_buckets(run.data['deploy']))
    assert any(bucket.get('weak_searches') == 1
               for bucket in _day_buckets(run.data['retro']))
    assert any(bucket.get('runs') == 1 for bucket in _day_buckets(run.data['clacoto']))
    assert any(bucket.get('run') == 1 for bucket in _day_buckets(run.data['recipes']))
    assert len(run.finishers) == 4  # tools, retro, clacoto, code_lint


def test_hour_pass_buckets_by_hour_key_only(tmp_path, monkeypatch):
    """The hour pass writes the same sections under hour keys and appends no finishers."""
    monkeypatch.setattr(stats, 'tool_stats_time_collect', lambda **kw: {})
    run = _make_run(str(tmp_path / 'probe'), hourly=True)
    _collect_all(run)
    hour_key = time.strftime('%Y-%m-%dT%H', time.localtime(NOW - 3600))
    for sid in TOOL_STATS_SECTIONS:
        assert not any('T' not in key for key in run.data[sid]), sid
    for sid in ('overview', 'tools', 'search', 'recipes', 'retro', 'clacoto',
                'hooks', 'deploy'):
        assert hour_key in run.data[sid], sid
    assert run.data['time'] == {}  # time is day-only: the hour pass writes nothing
    assert run.finishers == []


def test_an_answer_to_a_memory_draft_obeys_the_outcome_hook():
    """A confirmed or a skipped draft within ten minutes is the asked answer; silence and a late one are not."""
    from collections import defaultdict

    from clacoto.tool_.section_.tool_stats_section_rows import _tool_stats_journal_buckets
    journal = []
    for session, kind, delay in (('a', 'memory.skipped', 5), ('b', 'memory.trusted', 60),
                                 ('c', 'memory.skipped', 700), ('d', '', 0)):
        base = {'session': session, 'cwd': '/w/shop', 'project': 'shop'}
        journal.append({**base, 'kind': 'hook.decision', 't': NOON,
                        'payload': {'hook': 'outcome', 'verdict': 'deny', 'event': 'Stop', 'key': ''}})
        if kind:
            journal.append({**base, 'kind': kind, 't': NOON + delay, 'payload': {'intent': '', 'query': ''}})
    data = defaultdict(dict)
    _tool_stats_journal_buckets(journal, data, defaultdict(dict), '')
    rows = [bucket['hooks']['outcome'] for day in data['hooks'].values() for bucket in day.values()]
    assert (sum(row[0] for row in rows), sum(row[7] for row in rows)) == (4, 2)


def test_deploy_faillog_fixed_t_is_the_first_later_ok_run_of_the_repo():
    """A failed step is fixed by the first later run of the same repo with no failed step,
    never by an earlier ok run or a later ok run of another repo."""
    from collections import defaultdict

    from clacoto.tool_.section_.tool_stats_section_rows import _tool_stats_journal_buckets

    def step(t, run, repo, step_name, result):
        return {'t': t, 'kind': 'deploy.integrate', 'cwd': '/work/' + repo,
                'payload': {'repo': repo, 'run': run, 'step': step_name, 'result': result,
                            'seconds': 1.0}}

    journal = [
        step(T0, 'ok-early', 'alpha', 'land', 'ok'),                       # earlier ok: fixes nothing
        step(T0 + 100, 'bad', 'alpha', 'test', 'fail'),                    # fixed by ok at T0 + 300
        step(T0 + 200, 'ok-beta', 'beta', 'land', 'ok'),                   # another repo
        step(T0 + 300, 'ok-late', 'alpha', 'land', 'ok'),                  # first later ok of alpha
        step(T0 + 400, 'ok-later', 'alpha', 'land', 'ok'),                 # second later ok
        step(T0 + 500, 'bad-beta', 'beta', 'test', 'fail'),                # beta: no later ok
    ]
    data, items = defaultdict(dict), defaultdict(dict)
    _tool_stats_journal_buckets(journal, data, items, '')
    faillog = items['deploy']['faillog']
    assert faillog[f'alpha|test|{T0 + 100:.3f}']['fixed_t'] == T0 + 300
    assert faillog[f'beta|test|{T0 + 500:.3f}']['fixed_t'] is None


def _run_inputs(root):
    """One run, one find with hits, one weak find, one recipe, one miss and one retro card."""
    t = NOW - 3600
    events = [
        {'t': t, 'kind': 'run', 'project': 'probe', 'session': 's1', 'cwd': root,
         'name': 'probe_.own_tool', 'rc': 0, 'sec': 1.0},
        {'t': t, 'kind': 'run', 'project': 'probe', 'session': 's1', 'cwd': root,
         'name': 'clacoto.tool_.tool_usage', 'rc': 70, 'sec': 0.5},
        {'t': t, 'kind': 'find', 'project': 'probe', 'session': 's1', 'cwd': root,
         'query': 'screenshot a page', 'hits': ['clacoto_tools.web_.web_shot'],
         'n': 1, 'weak': False},
        {'t': t, 'kind': 'find', 'project': 'probe', 'session': 's1', 'cwd': root,
         'query': 'no such thing anywhere', 'hits': [], 'n': 0, 'weak': True},
        {'t': t, 'kind': 'recipe', 'project': 'probe', 'session': 's1', 'cwd': root,
         'recipe': 'shot-check'},
    ]
    journal = [
        {'t': t, 'kind': 'hook.timing', 'session': 's1', 'cwd': root,
         'payload': {'event': 'PreToolUse', 'total_ms': 12.0, 'budget_ms': 100.0,
                     'timings': {'check_a': 5.0}}},
        {'t': t, 'kind': 'hook.decision', 'session': 's1', 'cwd': root,
         'payload': {'hook': 'no_commit_hook', 'verdict': 'deny', 'key': 'k1'}},
        {'t': t, 'kind': 'find.show', 'session': 's1', 'cwd': root,
         'payload': {'query': 'screenshot a page',
                     'lexical': ['clacoto_tools.web_.web_shot']}},
        {'t': t, 'kind': 'deploy.integrate', 'session': 's1', 'cwd': root,
         'payload': {'repo': 'probe', 'step': 'land', 'result': 'ok', 'seconds': 3.0,
                     'commits': 1}},
        {'t': t, 'kind': 'tests.run', 'session': 's1', 'cwd': root,
         'payload': {'tool': 'pytest', 'result': 'ok', 'seconds': 2.0, 'tests': 3,
                     'failed': 0}},
        {'t': t, 'kind': 'tool.run', 'session': 's1', 'cwd': root,
         'payload': {'name': 'probe_.own_tool', 'rc': 0}},
    ]
    return {
        'events': events,
        'journal': journal,
        'recipes': [{'t': t, 'kind': 'recipe', 'session': 's1', 'cwd': root,
                     'recipe': 'shot-check',
                     'steps': [{'name': 'probe_.own_tool', 'rc': 0}]}],
        'misses': [{'t': t, 'session': 's1', 'project': 'probe', 'cwd': root,
                    'query': 'no such thing', 'step': 'No such thing'}],
        'retro_records': [{'ts': t, 'project': 'probe', 'session': 's1', 'card': 'card-1',
                           'items': {'searched_not_found': ['no such thing'],
                                     'hand_written': [], 'hook_blocks': [],
                                     'time_sinks': [],
                                     'suggestions': ['make a tool']}}],
    }


def _make_run(root, hourly=False):
    """A StatsRun over the synthetic inputs; the hour pass buckets by hour key."""
    inputs = _run_inputs(root)
    data = {sid: {} for sid in TOOL_STATS_SECTIONS}
    items = {sid: {} for sid in TOOL_STATS_SECTIONS}
    run = StatsRun(
        journal=inputs['journal'], journal_all=list(inputs['journal']),
        events=inputs['events'], recipes=inputs['recipes'], misses=inputs['misses'],
        data=data, items=items, now=NOW, since=NOW - 7 * 86400, days=7, root=root,
        project='', show_queries=True, catalog=[], aliases={}, outcome_map={},
        retro_records=inputs['retro_records'], recipes_path='', journal_path='',
        tokens_cache_path='', outcome_cache_path='', time_cache_path='',
        record_coverage=False, known_roots=[], run_cwds={}, roster=[])
    if hourly:
        from clacoto.tool_.tool_stats_base import tool_stats_base_hour_key
        run.hourly = True
        run.bucket_key = tool_stats_base_hour_key
        run.since = NOW - 24 * 3600
    return run


def _collect_all(run):
    """Run the shared rows prep once, then every section collect in list order."""
    tool_stats_section_rows(run)
    import importlib
    for name in TOOL_STATS_SECTIONS:
        module = importlib.import_module(
            f'clacoto.tool_.section_.tool_stats_{name}_section')
        getattr(module, f'tool_stats_{name}_section_collect')(run)


def _day_buckets(data):
    """Every project bucket of the single day (or hour) key a section carries."""
    assert len(data) == 1, list(data)
    return list(next(iter(data.values())).values())
