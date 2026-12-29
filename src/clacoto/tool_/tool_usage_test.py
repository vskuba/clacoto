"""Checks for tool_usage: the journal key and name key, load and log, the stats, the short map
and the synthetic/live predicate."""
import json
import os
import time

from clacoto.tool_ import tool_usage
from clacoto.tool_.tool_usage import (tool_usage_format, tool_usage_key, tool_usage_load, tool_usage_log,
                              tool_usage_name_key, tool_usage_probe, tool_usage_short_map,
                              tool_usage_stats)

INV = [{'module': 'a_.a_x', 'summary': 'make x'}, {'module': 'b_.b_y', 'summary': 'make y'},
       {'module': 'c_.c_z', 'summary': 'make z'}, {'module': 'd_.d_w', 'summary': ''}]


def test_key_from_hit_variants():
    assert tool_usage_key({'where': 'dashboard_/dashboard_diff.py'}) == 'dashboard_.dashboard_diff'
    assert tool_usage_key({'module': 'ci_.ci_which', 'where': 'x'}) == 'ci_.ci_which'
    assert tool_usage_key({'where': 'docs/a.md'}) == ''


def test_log_appends_private_file_and_never_raises(tmp_path, monkeypatch):
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)  # the test is about writing: an external switch-off must not interfere
    path = tmp_path / 'sub' / 'u.jsonl'
    assert tool_usage_log('run', 'app', str(path), name='a_.a_x', rc=0, sec=1)
    assert tool_usage_log('find', 'app', str(path), query='q', hits=['a_.a_x'])
    assert oct(os.stat(path).st_mode & 0o777) == '0o600'
    assert [e['kind'] for e in tool_usage_load(str(path))] == ['run', 'find']
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    assert tool_usage_log('run', 'app', str(path), name='x') is False
    monkeypatch.delenv('TOOL_USAGE_OFF')
    assert tool_usage_log('run', 'app', str(tmp_path)) is False  # a directory instead of a file: does not throw


def test_session_id_carried_from_either_console_env(tmp_path, monkeypatch):
    """The session number is carried by the console that made the call: Claude Code, subagent consoles or the hook payload."""
    from clacoto.tool_.tool_usage import TOOL_USAGE_SESSION_ENV, tool_usage_session_id
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    for name in TOOL_USAGE_SESSION_ENV:
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / 'u.jsonl'
    assert tool_usage_session_id() == ''
    tool_usage_log('find', 'tool_find', str(path), query='plain', hits=[])
    monkeypatch.setenv('DSH_SESSION_ID', 'continuous-11111111-2222-3333-4444-555555555555')
    tool_usage_log('find', 'tool_find', str(path), query='board', hits=[])
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')
    tool_usage_log('run', 'clacoto', str(path), name='x', session='from-hook')
    events = tool_usage_load(str(path))
    assert 'session' not in events[0]                                  # a manual terminal — without a number
    assert events[1]['session'] == 'continuous-11111111-2222-3333-4444-555555555555'
    assert events[2]['session'] == 'from-hook'                        # the hook payload outranks the environment
    monkeypatch.delenv('CLAUDE_CODE_SESSION_ID')
    monkeypatch.setenv('DSH_SESSION_ID', 'x' * 200)
    assert tool_usage_session_id() == 'x' * 64                        # the journal does not bloat


def test_load_skips_garbage_and_filters_project_and_days(tmp_path, monkeypatch):
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    path = tmp_path / 'u.jsonl'
    old = json.dumps({'t': 1, 'kind': 'run', 'project': 'app', 'name': 'old'})
    path.write_text(old + '\nnot json\n[1]\n')
    tool_usage_log('run', 'app', str(path), name='new')
    tool_usage_log('run', 'other', str(path), name='foreign')
    assert [e['name'] for e in tool_usage_load(str(path), project='app')] == ['old', 'new']
    assert [e['name'] for e in tool_usage_load(str(path), days=1, project='app')] == ['new']


def test_load_merges_journal_with_legacy_fallback(tmp_path, monkeypatch):
    """The reader cutover: `tool.*` events project into usage records; the legacy journal fills
    the pre-journal history and any later gap (a writer without the dual-write); a dual-written
    pair is not doubled; a journal-only event flows through; the read valve reads legacy alone."""
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    legacy = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(legacy))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    now = time.time()
    old = {'t': int(now - 30 * 86400), 'kind': 'run', 'project': 'app',
           'name': 'old_.old_x', 'rc': 0, 'session': 's'}
    legacy.write_text(json.dumps(old) + '\n', encoding='utf-8')   # legacy-only history, pre-journal
    assert tool_usage_log('run', 'app', str(legacy), name='fresh_.fresh_x', rc=0, session='s')
    assert [e['name'] for e in tool_usage_load()] == ['old_.old_x', 'fresh_.fresh_x']
    gap = dict(old, t=int(now) + 5, name='gap_.gap_x')            # a writer without the dual-write
    with legacy.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(gap) + '\n')
    assert [e['name'] for e in tool_usage_load()] == ['old_.old_x', 'fresh_.fresh_x', 'gap_.gap_x']
    clacoto_journal_append(kind='tool.run', payload={'name': 'only_.only_x', 'rc': 0},
                           session='s', project='app')            # journal-only event
    names = [e['name'] for e in tool_usage_load()]
    assert names.count('fresh_.fresh_x') == 1 and 'only_.only_x' in names
    assert [e['name'] for e in tool_usage_load(days=7)] == ['fresh_.fresh_x', 'only_.only_x', 'gap_.gap_x']
    monkeypatch.setenv('CLACOTO_JOURNAL_READ', '0')               # the valve: legacy alone
    assert [e['name'] for e in tool_usage_load()] == ['old_.old_x', 'fresh_.fresh_x', 'gap_.gap_x']


def test_journal_window_load_equals_the_full_parse(tmp_path, monkeypatch):
    """The windowed read answers exactly what parsing every byte of the same files would.

    Search: filtered journal load equals full parse, rotation truncation half-written line equal
    """
    from clacoto.clacoto.clacoto_journal import (clacoto_journal_append, clacoto_journal_legacy,
                                                 clacoto_journal_merge)
    from clacoto.tool_.tool_usage_journal import _usage_merge_key
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    legacy = tmp_path / 'usage.jsonl'
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(legacy))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    now = time.time()
    aged = journal.parent / 'events-20250101-000000.jsonl'        # rotated long before the window
    aged.write_text(json.dumps({'v': 1, 't': now - 5 * 86400, 'kind': 'tool.run',
                                'session': 's', 'project': 'app',
                                'payload': {'name': 'aged_.aged_x', 'rc': 0}}) + '\n',
                   encoding='utf-8')
    os.utime(aged, (now - 5 * 86400, now - 5 * 86400))
    assert tool_usage_log('find', 'app', str(legacy), query='q dual', hits=['x_.x_y'],
                          session='s')                            # a dual-written pair
    clacoto_journal_append('tool.run', {'name': 'only_.only_x', 'rc': 0},
                           session='s', project='app')            # journal-only event
    legacy.write_text(legacy.read_text(encoding='utf-8')          # legacy-only, compact spelling
                      + json.dumps({'t': int(now) + 1, 'kind': 'run', 'project': 'app',
                                    'name': 'gap_.gap_x', 'rc': 0, 'session': 's'},
                                   separators=(',', ':')) + '\n'
                      + 'nope, not json\n', encoding='utf-8')
    with journal.open('a', encoding='utf-8') as handle:           # foreign kind + a torn tail
        handle.write(json.dumps({'v': 1, 't': now, 'kind': 'tests.run', 'session': 's',
                                 'project': 'app', 'payload': {}}) + '\n')
        handle.write(json.dumps({'v': 1, 't': now, 'kind': 'tool.run', 'session': 's',
                                 'project': 'app',
                                 'payload': {'name': 'torn_.torn_x', 'rc': 0}})[:24])
    got = tool_usage_load(days=1)
    since = now - 86400                                           # the naive reference: parse all
    envelopes = []
    for spot in [aged, journal]:
        for line in spot.read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if (isinstance(event, dict) and event.get('t', 0) >= since
                    and str(event.get('kind') or '').startswith('tool.')):
                envelopes.append(event)
    old_rows = []
    for line in legacy.read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get('t', 0) >= since:
            old_rows.append(event)
    reference = clacoto_journal_merge(
        [r for r in (clacoto_journal_legacy(e) for e in envelopes) if r is not None],
        sorted(old_rows, key=lambda e: e.get('t', 0)), _usage_merge_key, slack=1)
    assert got == reference
    assert sorted(e.get('name') or e.get('query') for e in got) == \
        sorted(['only_.only_x', 'q dual', 'gap_.gap_x'])         # torn, aged, foreign: out


def test_journal_window_load_parses_only_what_a_probe_cannot_see(tmp_path, monkeypatch):
    """The amount read is the regression: a windowed load parses the window's own lines only.

    Search: journal load parses rows not bytes, prefilter count, whole history unread
    """
    from clacoto.clacoto import clacoto_journal
    from clacoto.tool_ import tool_usage_journal as usage_journal
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    legacy = tmp_path / 'usage.jsonl'
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(legacy))
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    now = time.time()
    aged = journal.parent / 'events-20250101-000000.jsonl'
    aged.write_text('\n'.join(json.dumps({'v': 1, 't': now - 5 * 86400 - i,
                                          'kind': 'tests.run', 'session': 's',
                                          'project': 'app', 'payload': {}})
                              for i in range(400)) + '\n', encoding='utf-8')
    os.utime(aged, (now - 5 * 86400, now - 5 * 86400))
    journal.write_text('\n'.join(
        [json.dumps({'v': 1, 't': now - 5 * 86400 - i, 'kind': 'tool.run', 'session': 's',
                     'project': 'app', 'payload': {'name': 'p_.p_%d' % i, 'rc': 0}})
         for i in range(400)]
        + [json.dumps({'v': 1, 't': now - 5 * 86400 - i, 'kind': 'tests.run', 'session': 's',
                       'project': 'app', 'payload': {}}) for i in range(400)]
        + [json.dumps({'v': 1, 't': now, 'kind': 'tool.run', 'session': 's', 'project': 'app',
                       'payload': {'name': 'p_.p_live', 'rc': 0}})]), encoding='utf-8')
    legacy.write_text('\n'.join(
        [json.dumps({'t': now - 5 * 86400 - i, 'kind': 'run', 'project': 'app',
                     'name': 'q_.q_%d' % i, 'rc': 0}) for i in range(800)]
        + [json.dumps({'t': now, 'kind': 'run', 'project': 'app',
                       'name': 'q_.q_live', 'rc': 0})]), encoding='utf-8')

    class _CountingJson:                                          # counts the parses, not the clock
        def __init__(self, real):
            self.real, self.parsed = real, 0

        def loads(self, text):
            self.parsed += 1
            return self.real.loads(text)

        def __getattr__(self, name):
            return getattr(self.real, name)

    counter = _CountingJson(json)
    monkeypatch.setattr(clacoto_journal, 'json', counter)         # one counter for both readers
    monkeypatch.setattr(usage_journal, 'json', counter)
    assert {e.get('name') or e.get('query') for e in tool_usage_load(days=1)} \
        == {'p_.p_live', 'q_.q_live'}                             # the tie on `t` carries no order
    assert counter.parsed <= 20                                   # 2 real lines + slack;
    # 2002 stale ones went by unread (the two modules count together)


def test_stats_counts_runs_find_outcome_and_failures():
    ev = [{'t': 100, 'kind': 'find', 'query': 'x', 'hits': ['a_.a_x', 'b_.b_y']},
          {'t': 160, 'kind': 'run', 'name': 'a_.a_x', 'rc': 0},
          {'t': 5000, 'kind': 'find', 'query': 'empty', 'hits': []},
          {'t': 9000, 'kind': 'find', 'query': 'no run', 'hits': ['b_.b_y']},
          {'t': 90000, 'kind': 'run', 'name': 'a_.a_x', 'rc': 1}]
    got = tool_usage_stats(ev)
    assert got['finds'] == {'total': 3, 'zero': 1, 'weak': 0, 'followed': 1}
    assert got['runs'] == [('a_.a_x', 2)] and got['declined'] == [('a_.a_x', 1)] and got['failed'] == []
    assert got['misses'] == ['empty', 'no run'] and got['shown']['b_.b_y'] == 2


def test_usage_counts_a_linked_used_after_pick_followed_outside_its_ten_minute_window():
    """A search links through the choice window even when the run lands after the usage window."""
    ev = [{'t': 1000, 'kind': 'find', 'query': 'screenshot of a web page',
           'hits': ['pkg.web_shot'], 'session': 's1'},
          {'t': 1700, 'kind': 'run', 'name': 'pkg.web_shot', 'rc': 0, 'session': 's1'}]
    plain = tool_usage_stats(ev)
    assert plain['finds']['followed'] == 0 and plain['misses'] == ['screenshot of a web page']
    linked = {'sid-1': {'outcome': 'used_after_pick', 'query': 'screenshot of a web page',
                        'session': 's1', 'tool': 'pkg.web_shot', 't': 1700}}
    got = tool_usage_stats(ev, choice_outcomes=linked)
    assert got['finds']['followed'] == 1 and got['misses'] == []


def test_name_key_normalizes_the_journal_forms():
    """The journal carries three forms of one tool name — the pip prefix, the short stem and the
    full module — and the counters must see them as one tool."""
    short_map = tool_usage_short_map(INV)
    assert short_map == {'a_x': 'a_.a_x', 'b_y': 'b_.b_y', 'c_z': 'c_.c_z', 'd_w': 'd_.d_w'}
    assert tool_usage_name_key('clacoto.a_.a_x') == 'a_.a_x'      # the pip-install form
    assert tool_usage_name_key('clacoto_tools.a_.a_x') == 'a_.a_x'  # the universal package is the same tool
    assert tool_usage_name_key('a_.a_x', short_map) == 'a_.a_x'   # the full form, unchanged
    assert tool_usage_name_key('a_x', short_map) == 'a_.a_x'      # the short stem expands
    assert tool_usage_name_key('a_x') == 'a_x'                    # no inventory — the name is the key
    assert tool_usage_name_key('') == '' and tool_usage_name_key(None) == ''


def test_a_hook_keeps_the_name_of_its_own_folder():
    """The runs of a hook stay one row of the statistics after its folder moved into the package."""
    assert tool_usage_name_key('clacoto.hook_.claude_hook.x') == 'claude_hook.x'
    assert tool_usage_name_key('clacoto_sample.hook_.claude_sample.x') == 'claude_sample.x'
    assert tool_usage_name_key('clacoto.hook_.hook_record') == 'hook_.hook_record'


def test_stats_counts_one_tool_across_name_forms():
    """Runs and shows under different name forms are one tool: one run count, one shown count,
    and a run within the window of a find counts as followed whatever form the hit carries."""
    ev = [{'t': 100, 'kind': 'find', 'query': 'x', 'hits': ['a_x']},          # the short stem in hits
          {'t': 160, 'kind': 'run', 'name': 'clacoto.a_.a_x', 'rc': 0},       # the pip form in runs
          {'t': 9000, 'kind': 'run', 'name': 'a_.a_x', 'rc': 70}]             # the full form, crashed
    got = tool_usage_stats(ev, INV)
    assert got['runs'] == [('a_.a_x', 2)] and got['failed'] == [('a_.a_x', 1)]
    assert got['finds'] == {'total': 1, 'zero': 0, 'weak': 0, 'followed': 1}  # the run followed the find
    assert got['shown']['a_.a_x'] == 1 and got['shown'].get('a_x') is None    # one key, not two
    idle = tool_usage_stats(ev, INV)['idle']
    assert 'a_.a_x' not in sum(idle.values(), [])        # its runs keep the tool out of the idle rows


def test_name_key_keeps_sibling_tools_apart():
    """`db_.db_query` and `db_.db_` are two tools: stem expansion must not collapse one into the other."""
    inv = [{'module': 'db_.db_query', 'summary': 'query'}, {'module': 'db_.db_', 'summary': 'console'}]
    short = tool_usage_short_map(inv)
    assert short == {'db_query': 'db_.db_query', 'db_': 'db_.db_'}
    assert tool_usage_name_key('db_query', short) == 'db_.db_query'
    assert tool_usage_name_key('db_', short) == 'db_.db_'
    assert tool_usage_name_key('clacoto.db_.db_query', short) == 'db_.db_query'   # the pip form of the same tool
    ev = [{'t': 1, 'kind': 'run', 'name': 'db_query', 'rc': 0},
          {'t': 2, 'kind': 'run', 'name': 'db_.db_', 'rc': 0},
          {'t': 3, 'kind': 'run', 'name': 'clacoto.db_.db_query', 'rc': 0}]
    assert dict(tool_usage_stats(ev, inv)['runs']) == {'db_.db_query': 2, 'db_.db_': 1}


def test_format_tells_inventory_tools_run_from_foreign_names():
    """The journal's distinct-run count exceeds the inventory — foreign and external names live there
    too: the header says which of the project's tools actually ran, no false "X of Y" subset."""
    ev = [{'t': 1, 'kind': 'run', 'name': 'a_.a_x', 'rc': 0},
          {'t': 2, 'kind': 'run', 'name': 'b_.b_y', 'rc': 0},
          {'t': 3, 'kind': 'run', 'name': 'toy-board', 'rc': 0}]
    got = tool_usage_stats(ev, INV)
    assert got['inventory_run'] == 2
    text = tool_usage_format(got, total_tools=len(INV))
    assert 'distinct tools 3 (inventory tools run 2 of 4)' in text


def test_idle_diagnosis_splits_three_causes():
    ev = [{'t': 1, 'kind': 'find', 'query': 'q', 'hits': ['b_.b_y']},
          {'t': 2, 'kind': 'run', 'name': 'a_.a_x', 'rc': 0}]
    probe = {'a_.a_x': 1, 'b_.b_y': 2, 'c_.c_z': 0, 'd_.d_w': 0}
    idle = tool_usage_stats(ev, INV, probe)['idle']
    assert idle == {'unfindable': ['c_.c_z', 'd_.d_w'], 'shown_not_run': ['b_.b_y'], 'never_surfaced': []}
    no_probe = tool_usage_stats(ev, INV)['idle']
    assert no_probe['never_surfaced'] == ['c_.c_z', 'd_.d_w']


def test_run_tool_is_never_idle_even_if_unfindable():
    ev = [{'t': 1, 'kind': 'run', 'name': 'c_.c_z', 'rc': 0}]
    assert 'c_.c_z' not in sum(tool_usage_stats(ev, INV, {'c_.c_z': 0})['idle'].values(), [])


def test_probe_ranks_by_own_summary_and_empty_summary_is_unfindable():
    table = {'make x': [{'module': 'b_.b_y'}, {'module': 'a_.a_x'}],
             'make y': [], 'make z': [{'where': 'c_/c_z.py'}]}
    got = tool_usage_probe(INV, lambda q, n: table[q], limit=2)
    assert got == {'a_.a_x': 2, 'b_.b_y': 0, 'c_.c_z': 1, 'd_.d_w': 0}


def test_format_mentions_causes_and_rate():
    ev = [{'t': 1, 'kind': 'find', 'query': 'q', 'hits': ['a_.a_x']}, {'t': 2, 'kind': 'run', 'name': 'a_.a_x', 'rc': 0}]
    text = tool_usage_format(tool_usage_stats(ev, INV, {'a_.a_x': 1, 'b_.b_y': 0, 'c_.c_z': 1, 'd_.d_w': 1}), total_tools=4)
    assert 'ended with a run of a found one 1 (100%)' in text and 'of 4' in text
    assert 'not findable even by their own description' in text and 'b_.b_y' in text


def test_find_project_search_writes_find_event(tmp_path, monkeypatch):
    from clacoto.tool_.tool_find_project import ToolFindProject

    src = tmp_path / 'zed' / 'src'
    (src / 'z_').mkdir(parents=True)
    (src / 'z_' / 'z_x.py').write_text('def z_x():\n    """Export the report data."""\n', encoding='utf-8')

    class P(ToolFindProject):
        def roots(self): return [src]
        def entry(self): return 'bin/zed find'
        def local(self, query, limit):
            return [{'name': 'x', 'where': 'z_/z_x.py', 'summary': 'Export the report data', 'score': 9}]

    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    P().search('export report data')
    event = tool_usage_load(str(tmp_path / 'u.jsonl'))[0]
    assert event['kind'] == 'find' and event['project'] == 'zed' and event['query'] == 'export report data'
    assert 'z_.z_x' in event['hits']


def test_log_is_silent_under_pytest_without_explicit_path(monkeypatch):
    monkeypatch.delenv('TOOL_USAGE_FILE', raising=False)
    assert tool_usage_log('run', 'app', name='x') is False


def test_probe_leaves_no_journal_and_restores_switch(tmp_path, monkeypatch):
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    tool_usage_probe(INV[:1], lambda q, n: [tool_usage_log('find', 'app', query=q)] and [])
    assert not (tmp_path / 'u.jsonl').exists() and 'TOOL_USAGE_OFF' not in os.environ


def test_probe_dedupes_repeated_module_hits():
    hits = [{'module': 'b_.b_y'}, {'module': 'b_.b_y'}, {'module': 'a_.a_x'}]
    assert tool_usage_probe(INV[:1], lambda q, n: hits, limit=2) == {'a_.a_x': 2}


def test_func_key_and_probe_by_function():
    from clacoto.tool_.tool_usage import tool_usage_func_key
    assert tool_usage_func_key({'where': 'a_/a_x.py', 'name': 'a_x_run'}) == 'a_.a_x:a_x_run'
    assert tool_usage_func_key({'where': 'docs/a.md', 'name': 'x'}) == ''
    inv = [{'module': 'a_.a_x:a_x_run', 'summary': 'run'}, {'module': 'a_.a_x:a_x_stop', 'summary': 'stop'}]
    hits = [{'where': 'a_/a_x.py', 'name': 'a_x_run'}]
    assert tool_usage_probe(inv, lambda q, n: hits, key=tool_usage_func_key) == {'a_.a_x:a_x_run': 1, 'a_.a_x:a_x_stop': 0}


def test_catalog_probe_skips_private_tests_and_empty(tmp_path):
    from clacoto.tool_.tool_usage import tool_usage_catalog_probe
    ns = tmp_path / 'z_'
    ns.mkdir()
    (ns / 'z_job.py').write_text('def z_job_paint_fence():\n    """Paint the fence with green paint."""\n\n'
                                 'def _hidden():\n    """Hidden."""\n\ndef z_job_bare():\n    pass\n')
    (ns / 'z_job_test.py').write_text('def test_x():\n    """Test."""\n')
    assert tool_usage_catalog_probe(str(tmp_path)) == {'z_.z_job:z_job_paint_fence': 1}


def test_direct_tool_find_cli_logs_find(tmp_path, monkeypatch):
    """Calling the tool_find CLI directly logs a find event with the project, query and hits."""
    import sys
    import clacoto.tool_.tool_find as tf
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setattr(sys, 'argv', ['tool_find', 'paint', 'fence'])
    monkeypatch.setattr(tf, 'tool_find', lambda *a, **k: [{'where': 'z_/z_job.py', 'name': 'z', 'coverage': 1.0,
                                                           'score': 1, 'weight': 1, 'confidence': 74.4,
                                                           'kind': 'func', 'summary': 's'}])
    monkeypatch.setattr(tf, 'tool_find_text', lambda found: '')
    tf.tool_find_main()
    events = [e for e in tool_usage_load(str(tmp_path / 'u.jsonl')) if e['kind'] == 'find']  # the recipe block writes its own events
    event = events[0]
    assert event['project'] == 'tool_find' and event['query'] == 'paint fence' and event['hits'] == ['z_.z_job']
    assert event['confidence'] == 74.4 and event['verdict'] == 'weak'


def test_catalog_probe_skips_cli_main(tmp_path):
    from clacoto.tool_.tool_usage import tool_usage_catalog_probe
    ns = tmp_path / 'z_'
    ns.mkdir()
    (ns / 'z_job.py').write_text('def main():\n    """CLI: paint launch."""\n')
    assert tool_usage_catalog_probe(str(tmp_path)) == {}


def test_crash_and_signal_are_failures_rc_one_two_are_declines():
    ev = [{'t': 1, 'kind': 'run', 'name': 'x', 'rc': 70}, {'t': 2, 'kind': 'run', 'name': 'x', 'rc': 137},
          {'t': 3, 'kind': 'run', 'name': 'y', 'rc': 1}, {'t': 4, 'kind': 'run', 'name': 'y', 'rc': 2},
          {'t': 5, 'kind': 'run', 'name': 'z', 'rc': 0}]
    got = tool_usage_stats(ev)
    assert got['failed'] == [('x', 2)] and got['declined'] == [('y', 2)]
    text = tool_usage_format(got)
    assert 'Crash (traceback' in text and 'Answer "no"' in text


def test_other_nonzero_codes_are_refusals_not_crashes():
    # A tool's documented refusal codes (not found / bad args / a check) are not defects.
    ev = [{'t': i, 'kind': 'run', 'name': 'x', 'rc': rc}
          for i, rc in enumerate((3, 4, 5, 6, 10, 23, 120), start=1)]
    got = tool_usage_stats(ev)
    assert got['failed'] == [] and got['declined'] == [('x', 7)]


def test_synthetic_marker_and_live_predicate(tmp_path, monkeypatch):
    """The synthetic scope marks a write, and the live predicate tells synthetic from live records."""
    from clacoto.tool_.tool_usage import (tool_usage_event_live, tool_usage_synthetic_scope,
                                          TOOL_USAGE_PROBE_ENV, TOOL_USAGE_SYNTHETIC_ENV)
    import json
    path = str(tmp_path / 'usage.jsonl')
    monkeypatch.setenv('TOOL_USAGE_OFF', '0')
    monkeypatch.delenv(TOOL_USAGE_PROBE_ENV, raising=False)
    with tool_usage_synthetic_scope():
        tool_usage_log('run', 'alpha', path, name='x', rc=70, session='s1', cwd=str(tmp_path))
    # An explicit live cwd: the suite may run from a card worktree, whose cwd is synthetic by rule.
    tool_usage_log('run', 'alpha', path, name='x', rc=70, session='s1', cwd=str(tmp_path))
    rows = [json.loads(line) for line in tmp_path.joinpath('usage.jsonl').read_text().splitlines()]
    assert rows[0]['synthetic'] is True and 'synthetic' not in rows[1]
    assert not tool_usage_event_live(rows[0]) and tool_usage_event_live(rows[1])
    assert TOOL_USAGE_SYNTHETIC_ENV not in __import__('os').environ


def test_weak_finds_counted_and_listed_once():
    ev = [{'t': 1, 'kind': 'find', 'query': 'fax', 'hits': ['w_.w'], 'best': 0.3, 'weak': True},
          {'t': 2, 'kind': 'find', 'query': 'fax', 'hits': ['w_.w'], 'best': 0.3, 'weak': True},
          {'t': 3, 'kind': 'find', 'query': 'base', 'hits': ['d_.d'], 'best': 1.0, 'weak': False}]
    got = tool_usage_stats(ev)
    assert got['finds']['weak'] == 2 and got['weak'] == ['fax', 'fax']
    text = tool_usage_format(got)
    assert 'weak 2' in text and text.count('"fax"') == 2  # once in «weak», once in «Queries without an outcome»


def test_find_project_logs_best_and_weak(tmp_path, monkeypatch):
    import clacoto.tool_.tool_find_project as base
    from clacoto.tool_.tool_find_project import ToolFindProject

    class P(ToolFindProject):
        def roots(self): return []
        def entry(self): return 'bin/zed find'

    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setattr(base, 'tool_find', lambda *a, **k: [
        {'kind': 'func', 'where': 'w_/w_x.py', 'name': 'w_x', 'coverage': 0.3, 'weight': 1.0,
         'confidence': 10.0}])
    P().search('send a fax')
    monkeypatch.setattr(base, 'tool_find', lambda *a, **k: [
        {'kind': 'func', 'where': 'w_/w_x.py', 'name': 'w_x', 'coverage': 1.0, 'weight': 30.0,
         'confidence': 100.0}])
    P().search('database query')
    first, second = tool_usage_load(str(tmp_path / 'u.jsonl'))
    assert (first['best'], first['weak']) == (0.3, True) and (second['best'], second['weak']) == (1.0, False)


def test_smoke_dir_record_is_synthetic():
    """A record from the deploy smoke temp directory is the smoke's probe, also when old and unmarked."""
    assert tool_usage.tool_usage_synthetic_origin('', '/tmp/deploy_smoke_ab12/no_project') == 'smoke'
    assert not tool_usage.tool_usage_event_live({'cwd': '/tmp/deploy_smoke_x/new_layout', 'query': 'q'})
    assert tool_usage.tool_usage_synthetic_origin('', '/var/www/site') == ''


def test_is_probe_follows_the_probe_flag(monkeypatch):
    """The probe flag in the environment makes tool_usage_is_probe true; without it — false."""
    monkeypatch.delenv(tool_usage.TOOL_USAGE_SYNTHETIC_ENV, raising=False)
    monkeypatch.delenv(tool_usage.TOOL_USAGE_PROBE_ENV, raising=False)
    assert not tool_usage.tool_usage_is_probe()
    monkeypatch.setenv(tool_usage.TOOL_USAGE_PROBE_ENV, '1')
    assert tool_usage.tool_usage_is_probe()


def test_machinery_label_is_not_a_project():
    """`tool_usage_machinery_label`: the search naming itself is not a repository's name.

    The Dec 6–7 bench burst bound its finds to the writer module ('tool_find', the sub-module
    'tool_find_steps', dotted forms); `tool_findings` only begins like a stem and stays a name.
    """
    assert tool_usage.tool_usage_machinery_label('tool_find')
    assert tool_usage.tool_usage_machinery_label('tool_find_steps')
    assert tool_usage.tool_usage_machinery_label('clacoto.tool_.tool_recipe')
    assert tool_usage.tool_usage_machinery_label('recipe')
    assert not tool_usage.tool_usage_machinery_label('tool_findings')
    assert not tool_usage.tool_usage_machinery_label('acme')
    assert not tool_usage.tool_usage_machinery_label('clacoto')     # the real repository
    assert not tool_usage.tool_usage_machinery_label('')


def test_event_project_falls_from_a_machinery_label_to_the_cwd():
    """`tool_usage_event_project`: a bench label says nothing; the working directory still does."""
    assert tool_usage.tool_usage_event_project({'project': 'tool_find'}) == ''
    assert tool_usage.tool_usage_event_project({'project': 'tool_find_steps', 'cwd': ''}) == ''
    assert tool_usage.tool_usage_event_project({'project': 'acme'}) == 'acme'
    # a probe run from a real checkout: the label is skipped, the cwd names the project (worktree
    # copies fold to their repository by the same bash-owner rule the journal uses)
    assert tool_usage.tool_usage_event_project(
        {'project': 'tool_find', 'cwd': '/srv/work/acme'}) == 'acme'


def test_event_project_prefers_the_cwd_over_a_stale_inherited_label():
    """A label inherited from another checkout never outranks the directory where work happened."""
    assert tool_usage.tool_usage_event_project(
        {'project': 'clacoto', 'cwd': '/var/www/shop-service-ai'}) == 'shop-service-ai'
    assert tool_usage.tool_usage_event_project(
        {'project': 'clacoto', 'cwd': '/srv/work/acme/.claude/worktrees/card'}) == 'acme'
