import json
import os

from clacoto.tool_.tool_usage import (tool_usage_format, tool_usage_key, tool_usage_load, tool_usage_log,
                              tool_usage_probe, tool_usage_stats)

INV = [{'module': 'a_.a_x', 'summary': 'делать икс'}, {'module': 'b_.b_y', 'summary': 'делать игрек'},
       {'module': 'c_.c_z', 'summary': 'делать зет'}, {'module': 'd_.d_w', 'summary': ''}]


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


def test_stats_counts_runs_find_outcome_and_failures():
    ev = [{'t': 100, 'kind': 'find', 'query': 'икс', 'hits': ['a_.a_x', 'b_.b_y']},
          {'t': 160, 'kind': 'run', 'name': 'a_.a_x', 'rc': 0},
          {'t': 5000, 'kind': 'find', 'query': 'пусто', 'hits': []},
          {'t': 9000, 'kind': 'find', 'query': 'без запуска', 'hits': ['b_.b_y']},
          {'t': 90000, 'kind': 'run', 'name': 'a_.a_x', 'rc': 1}]
    got = tool_usage_stats(ev)
    assert got['finds'] == {'total': 3, 'zero': 1, 'weak': 0, 'followed': 1}
    assert got['runs'] == [('a_.a_x', 2)] and got['declined'] == [('a_.a_x', 1)] and got['failed'] == []
    assert got['misses'] == ['пусто', 'без запуска'] and got['shown']['b_.b_y'] == 2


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
    table = {'делать икс': [{'module': 'b_.b_y'}, {'module': 'a_.a_x'}],
             'делать игрек': [], 'делать зет': [{'where': 'c_/c_z.py'}]}
    got = tool_usage_probe(INV, lambda q, n: table[q], limit=2)
    assert got == {'a_.a_x': 2, 'b_.b_y': 0, 'c_.c_z': 1, 'd_.d_w': 0}


def test_format_mentions_causes_and_rate():
    ev = [{'t': 1, 'kind': 'find', 'query': 'q', 'hits': ['a_.a_x']}, {'t': 2, 'kind': 'run', 'name': 'a_.a_x', 'rc': 0}]
    text = tool_usage_format(tool_usage_stats(ev, INV, {'a_.a_x': 1, 'b_.b_y': 0, 'c_.c_z': 1, 'd_.d_w': 1}), total_tools=4)
    assert 'ended with a run of a found one 1 (100%)' in text and 'of 4' in text
    assert 'not findable even by their own description' in text and 'b_.b_y' in text


def test_find_project_search_writes_find_event(tmp_path, monkeypatch):
    from clacoto.tool_.tool_find_project import ToolFindProject

    class P(ToolFindProject):
        def roots(self): return []
        def entry(self): return 'bin/zed find'
        def local(self, query, limit): return [{'name': 'x', 'where': 'z_/z_x.py', 'summary': 's', 'score': 9}]

    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    P().search('сделать иксы')
    event = tool_usage_load(str(tmp_path / 'u.jsonl'))[0]
    assert event['kind'] == 'find' and event['project'] == 'zed' and event['query'] == 'сделать иксы'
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
    inv = [{'module': 'a_.a_x:a_x_run', 'summary': 'бег'}, {'module': 'a_.a_x:a_x_stop', 'summary': 'стоп'}]
    hits = [{'where': 'a_/a_x.py', 'name': 'a_x_run'}]
    assert tool_usage_probe(inv, lambda q, n: hits, key=tool_usage_func_key) == {'a_.a_x:a_x_run': 1, 'a_.a_x:a_x_stop': 0}


def test_catalog_probe_skips_private_tests_and_empty(tmp_path):
    from clacoto.tool_.tool_usage import tool_usage_catalog_probe
    ns = tmp_path / 'z_'
    ns.mkdir()
    (ns / 'z_job.py').write_text('def z_job_paint_fence():\n    """Покрасить забор зелёной краской."""\n\n'
                                 'def _hidden():\n    """Скрытое."""\n\ndef z_job_bare():\n    pass\n')
    (ns / 'z_job_test.py').write_text('def test_x():\n    """Тест."""\n')
    assert tool_usage_catalog_probe(str(tmp_path)) == {'z_.z_job:z_job_paint_fence': 1}


def test_direct_tool_find_cli_logs_find(tmp_path, monkeypatch):
    import sys
    import clacoto.tool_.tool_find as tf
    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setattr(sys, 'argv', ['tool_find', 'покрасить', 'забор'])
    monkeypatch.setattr(tf, 'tool_find', lambda *a, **k: [{'where': 'z_/z_job.py', 'name': 'z', 'coverage': 1.0,
                                                           'score': 1, 'weight': 1, 'kind': 'func', 'summary': 's'}])
    monkeypatch.setattr(tf, 'tool_find_text', lambda found: '')
    tf.main()
    events = [e for e in tool_usage_load(str(tmp_path / 'u.jsonl')) if e['kind'] == 'find']  # the recipe block writes its own events
    event = events[0]
    assert event['project'] == 'tool_find' and event['query'] == 'покрасить забор' and event['hits'] == ['z_.z_job']


def test_catalog_probe_skips_cli_main(tmp_path):
    from clacoto.tool_.tool_usage import tool_usage_catalog_probe
    ns = tmp_path / 'z_'
    ns.mkdir()
    (ns / 'z_job.py').write_text('def main():\n    """CLI: запуск покраски."""\n')
    assert tool_usage_catalog_probe(str(tmp_path)) == {}


def test_crash_and_signal_are_failures_rc_one_two_are_declines():
    ev = [{'t': 1, 'kind': 'run', 'name': 'x', 'rc': 70}, {'t': 2, 'kind': 'run', 'name': 'x', 'rc': 137},
          {'t': 3, 'kind': 'run', 'name': 'y', 'rc': 1}, {'t': 4, 'kind': 'run', 'name': 'y', 'rc': 2},
          {'t': 5, 'kind': 'run', 'name': 'z', 'rc': 0}]
    got = tool_usage_stats(ev)
    assert got['failed'] == [('x', 2)] and got['declined'] == [('y', 2)]
    text = tool_usage_format(got)
    assert 'Crash (traceback' in text and 'Answer "no"' in text


def test_weak_finds_counted_and_listed_once():
    ev = [{'t': 1, 'kind': 'find', 'query': 'факс', 'hits': ['w_.w'], 'best': 0.3, 'weak': True},
          {'t': 2, 'kind': 'find', 'query': 'факс', 'hits': ['w_.w'], 'best': 0.3, 'weak': True},
          {'t': 3, 'kind': 'find', 'query': 'база', 'hits': ['d_.d'], 'best': 1.0, 'weak': False}]
    got = tool_usage_stats(ev)
    assert got['finds']['weak'] == 2 and got['weak'] == ['факс', 'факс']
    text = tool_usage_format(got)
    assert 'weak 2' in text and text.count('"факс"') == 2  # once in «weak», once in «Queries without an outcome»


def test_find_project_logs_best_and_weak(tmp_path, monkeypatch):
    import clacoto.tool_.tool_find_project as base
    from clacoto.tool_.tool_find_project import ToolFindProject

    class P(ToolFindProject):
        def roots(self): return []
        def entry(self): return 'bin/zed find'

    monkeypatch.setenv('TOOL_USAGE_FILE', str(tmp_path / 'u.jsonl'))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.setattr(base, 'tool_find', lambda *a, **k: [
        {'kind': 'func', 'where': 'w_/w_x.py', 'name': 'w_x', 'coverage': 0.3}])
    P().search('отправить факс')
    monkeypatch.setattr(base, 'tool_find', lambda *a, **k: [
        {'kind': 'func', 'where': 'w_/w_x.py', 'name': 'w_x', 'coverage': 1.0}])
    P().search('запрос к базе')
    first, second = tool_usage_load(str(tmp_path / 'u.jsonl'))
    assert (first['best'], first['weak']) == (0.3, True) and (second['best'], second['weak']) == (1.0, False)
