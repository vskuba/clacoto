"""Tests of the agent-as-reranker choices: plan, compact block, mechanical capture, memory, none_fit.

Every test stands in a temp project and a temp journal; the real home, the real project memory and
any model service are never touched. The search path makes no model subprocess or network call.
"""
import json
import os
import socket
import time
import subprocess
import urllib.request
from pathlib import Path

import pytest

import clacoto.tool_.tool_find_choices as choices
from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.tool_.outcome import outcome_store as store
from clacoto.tool_.outcome.outcome import outcome_intent_id
from clacoto.tool_.tool_find_choices import (
    tool_find_choices_capture,
    tool_find_choices_close,
    tool_find_choices_context,
    tool_find_choices_lines,
    tool_find_choices_pending_load,
    tool_find_choices_pending_save,
    tool_find_choices_plan,
)
from clacoto.tool_.tool_find_memory import tool_find_memory_lines, tool_find_memory_read
from clacoto.tool_.tool_usage_bash import tool_usage_bash_cct_modules


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A temp project, temp journals, temp settings, and no model/setting env leakage."""
    root = tmp_path / 'proj'
    (root / '.clacoto' / 'memory' / 'local').mkdir(parents=True)
    (root / '.git').write_text('gitdir: test\n', encoding='utf-8')
    (root / 'src' / 'demo_').mkdir(parents=True)
    (root / 'src' / 'demo_' / 'demo_do.py').write_text(
        'def demo_do():\n    """Demo tool.\n\n    Search: demo tool choice; choose demo tool."""\n',
        encoding='utf-8')
    monkeypatch.chdir(root)
    monkeypatch.setenv('TOOL_FIND_JOURNAL_FILE', str(tmp_path / 'recipes.jsonl'))
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's-test')
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(tmp_path / 'events.jsonl'))
    monkeypatch.setenv('CLACOTO_SETTINGS_FILE', str(tmp_path / 'settings.json'))
    monkeypatch.setenv('TOOL_MISSING_FILE', str(tmp_path / 'missing.jsonl'))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    for name in ('CLACOTO_SEARCH_FOUND_MIN_PERCENT', 'CLACOTO_SEARCH_WEAK_MIN_PERCENT',
                 'CLACOTO_SEARCH_AMBIGUOUS_MARGIN', 'CLACOTO_SEARCH_CHOICES_K',
                 'CLACOTO_SEARCH_CHOICE_LINK_MINUTES', 'CLACOTO_SEARCH_CHOICE_LINK_CALLS'):
        monkeypatch.delenv(name, raising=False)
    return root


def test_pending_dir_is_the_journal_file_folder(env, tmp_path):
    """The pending choice files live beside the journal file — the journal's one folder rule."""
    assert choices._pending_dir() == tmp_path
    assert choices._pending_path('s-test') == tmp_path / 'pending-s-test.json'


def test_weak_and_ambiguous_plan_lists_numbered_choices_compactly():
    """A weak or ambiguous search offers the top K as numbered described run lines, at most lines."""
    weak = tool_find_choices_plan('demo tool', [_hit('a', 10.0), _hit('b', 9.0), _hit('c', 8.0)],
                                  verdict='weak', k=3)
    assert [c['name'] for c in weak['choices']] == ['a', 'b', 'c']
    lines = tool_find_choices_lines(weak['choices'])
    assert len(lines) == 4 and len(lines) <= 6
    assert lines[0].startswith('1. ')
    assert 'Useful tool.' in lines[0] and 'run: cct demo_.a' in lines[0]
    assert lines[-1] == choices.TOOL_FIND_CHOICES_INSTRUCTION
    assert tool_find_choices_context(weak['choices']).endswith(choices.TOOL_FIND_CHOICES_INSTRUCTION)

    ambiguous = tool_find_choices_plan('demo tool', [_hit('a', 30.0), _hit('b', 25.0)],
                                       verdict='confident')
    assert ambiguous['ambiguous'] is True and [c['name'] for c in ambiguous['choices']] == ['a', 'b']

    confident = tool_find_choices_plan('demo tool', [_hit('a', 40.0), _hit('b', 10.0)],
                                       verdict='confident')
    assert confident['choices'] == [] and confident['ambiguous'] is False

    none = tool_find_choices_plan('demo tool', [_hit('a', 10.0), _hit('b', 9.0)],
                                  verdict='none')
    assert none['choices'] == []


def test_plan_keeps_the_human_top_row_and_each_rows_own_evidence():
    """The human hint gets a shown row for a confident top and each row's own weight and percent."""
    hits = [
        {'name': 'first_tool', 'weight': 12.0, 'confidence': 55.0, 'perfect_weight': 21.8,
         'kind': 'func', 'where': 'src/demo_/first_tool.py', 'summary': 'First.',
         'run': 'cct demo_.first_tool'},
        {'name': 'second_tool', 'weight': 8.0, 'confidence': 37.0, 'perfect_weight': 21.6,
         'kind': 'func', 'where': 'src/demo_/second_tool.py', 'summary': 'Second.',
         'run': 'cct demo_.second_tool'},
    ]

    confident = tool_find_choices_plan('demo tool', hits, verdict='confident')
    assert confident['choices'] == []
    assert [row['name'] for row in confident['shown']] == ['first_tool']
    assert confident['shown'][0]['weight'] == 12.0
    assert confident['shown'][0]['confidence'] == 55.0
    assert confident['shown'][0]['perfect_weight'] == 21.8

    weak = tool_find_choices_plan('demo tool', hits, verdict='weak')
    assert weak['shown'] == weak['choices']
    assert [row['confidence'] for row in weak['shown']] == [55.0, 37.0]

    none = tool_find_choices_plan('demo tool', hits, verdict='none')
    assert none['choices'] == [] and none['shown'] == []


@pytest.mark.parametrize('module, root, origin', [
    ('db_.db_query', 'shop/.clacoto/tools', 'project'), ('clacoto_tools.web_.web_shot', 'x/y', 'layer'),
    ('board_.board', 'site-packages/board', 'extension'), ('lekalo14.engine', 'x/y', 'package'), ('db_.db_query', '', '')])
def test_a_choice_says_whose_the_tool_is(monkeypatch, module, root, origin):
    """The root of the finding names its owner, and the journal keeps the word."""
    from clacoto.tool_.tool_find_journal import _choices_of
    monkeypatch.setattr('clacoto.tool_.tool_find_roots.tool_find_roots_extension_rows_cached',
                        lambda: [(Path('/env/site-packages/board'), 'board')])
    choice = choices._choice_of({'name': 'one', 'module': module, 'where': module.replace('.', '/') + '.py', 'root': root})
    assert choice.get('origin', '') == origin
    assert _choices_of([choice])[0].get('origin', '') == origin


def test_agent_choice_lines_ignore_the_human_evidence_fields():
    """Weight and percent ride along for the human hint but never change the agent's text."""
    bare = {'name': 'demo_do', 'label': 'demo_do', 'tool': 'demo_.demo_do',
            'where': 'src/demo_/demo_do.py', 'summary': 'Demo tool.',
            'run': 'cct demo_.demo_do'}
    enriched = {**bare, 'weight': 12.0, 'confidence': 55.0, 'perfect_weight': 21.8}

    assert tool_find_choices_lines([enriched]) == tool_find_choices_lines([bare])
    assert tool_find_choices_context([enriched]) == tool_find_choices_context([bare])
    assert 'weight' not in tool_find_choices_context([enriched])
    assert '55%' not in tool_find_choices_context([enriched])


def test_choice_limits_follow_env_over_setting_over_default(env, monkeypatch):
    """The margin and K settings are read through the one setting registry."""
    monkeypatch.setenv('CLACOTO_SEARCH_AMBIGUOUS_MARGIN', '2.0')
    monkeypatch.setenv('CLACOTO_SEARCH_CHOICES_K', '2')
    plan = tool_find_choices_plan('demo tool', [_hit('a', 30.0), _hit('b', 29.0), _hit('c', 1.0)],
                                  verdict='confident')
    assert plan['ambiguous'] is True and len(plan['choices']) == 2
    assert choices.tool_find_choices_limits() == (2.0, 2)


def test_capture_chosen_links_journal_and_learns_memory(env):
    """A listed cct/import in the next call journals chosen:<tool> with the search id and trusts it."""
    _pending(env)
    session = 's-1'
    outcome = tool_find_choices_capture(session, ['demo_.demo_do'])
    assert outcome == 'chosen:demo_.demo_do'
    assert tool_find_choices_pending_load(session) is None
    events = [e for e in clacoto_journal_load(kind='find.choice')
              if (e.get('payload') or {}).get('search_id') == 'sid-1']
    assert events and events[-1]['payload']['outcome'] == 'chosen:demo_.demo_do'
    assert events[-1]['session'] == session
    assert events[-1]['payload']['rank'] == 1
    assert events[-1]['payload']['picked_from_list'] is True
    assert events[-1]['payload']['rank_1'] is True
    state = store.outcome_store_local_load(env, outcome_intent_id('demo tool choice'))
    assert state and state.get('record', {}).get('do') == ['cct demo_.demo_do']
    read = tool_find_memory_read('demo tool choice')
    assert read['memory'] == 'trusted' and read['source'] == 'chosen'
    assert '(from memory)' in tool_find_memory_lines(read)


def test_pending_closes_as_none_fit_when_no_listed_tool_runs(env):
    """No listed choice before Stop is a none_fit miss signal linked to the same search id."""
    _pending(env)
    assert tool_find_choices_close('s-1') == 'none_fit'
    assert tool_find_choices_pending_load('s-1') is None
    events = [e for e in clacoto_journal_load(kind='find.choice')
              if (e.get('payload') or {}).get('search_id') == 'sid-1']
    assert events and events[-1]['payload']['outcome'] == 'none_fit'
    assert Path(os.environ['TOOL_MISSING_FILE']).exists()


def test_a_probe_waits_for_no_tool(env):
    """A check of the search itself is not a need: it leaves no pending choice, so no miss follows."""
    record = {'search_id': 'probe-1', 'query': 'demo', 'choices': [{'name': 'demo_do', 'tool': 'demo_.demo_do'}]}
    assert tool_find_choices_pending_save('s-1', {**record, 'synthetic': True}) is False
    assert tool_find_choices_pending_load('s-1') is None
    assert tool_find_choices_pending_save('s-1', record) is True


def test_chain_none_fit_records_one_miss_per_searched_step(env, monkeypatch):
    """A chain that ends none_fit records each searched step with its chain id and index.

    The whole query is not a step: the two weak searched steps are the misses, and the agent-work
    step is not searched at all, so it never gets a miss row.
    """
    import clacoto.tool_.tool_missing as missing_mod
    from clacoto.tool_ import tool_find_journal as find_journal
    from clacoto.tool_.tool_missing import tool_missing_load

    monkeypatch.setattr(missing_mod, 'claude_session_transcript_path',
                        lambda session, cwd='': '')
    query = ('find the last error in a log file find the code line that raised an error '
             'write a short markdown note')
    steps = [
        {'text': 'find the last error in a log file', 'lexical': 'systemd_journal_tail',
         'lexical_score': 17.7, 'confidence': 82.42, 'verdict': 'weak',
         'choices': [_choice('demo_do')], 'ambiguous': True,
         'chain_id': 'cid-chain', 'step_index': 1, 'agent': False},
        {'text': 'find the code line that raised an error', 'lexical': 'git_command_need',
         'lexical_score': 9.89, 'confidence': 52.39, 'verdict': 'weak',
         'choices': [_choice('demo_other')], 'ambiguous': True,
         'chain_id': 'cid-chain', 'step_index': 2, 'agent': False},
        {'text': 'write a short markdown note', 'verdict': 'agent',
         'choices': [], 'ambiguous': False,
         'chain_id': 'cid-chain', 'step_index': 3, 'agent': True},
    ]
    assert find_journal.tool_find_journal_add(query, find_journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
                                              steps, search_id='sid-chain', chain_id='cid-chain',
                                              split_by='agent')
    record, = find_journal.tool_find_journal_load()
    session = str(record['session'])
    assert tool_find_choices_pending_save(session, record)
    assert tool_find_choices_close(session) == 'none_fit'

    rows = tool_missing_load()
    assert [row['step'] for row in rows] == ['find the last error in a log file',
                                             'find the code line that raised an error']
    assert all(row.get('chain_id') == 'cid-chain' for row in rows)
    assert [row.get('step_index') for row in rows] == [1, 2]
    assert all(row['step'] not in (query, 'write a short markdown note') for row in rows)


def test_chain_none_fit_skips_confident_and_agent_steps(env, monkeypatch):
    """Only a searched step that ended unconfident is a miss; a confident step and agent work are not."""
    import clacoto.tool_.tool_missing as missing_mod
    from clacoto.tool_.tool_missing import tool_missing_load

    monkeypatch.setattr(missing_mod, 'claude_session_transcript_path',
                        lambda session, cwd='': '')
    session = 's-chain-filter'
    record = {'t': time.time(), 'session': session, 'cwd': str(env), 'kind': 'chain',
              'search_id': 'sid-filter', 'chain_id': 'cid-filter',
              'query': 'confident step weak step agent step',
              'choices': [_choice('demo_weak')],
              'steps': [
                  {'text': 'confident step', 'verdict': 'confident', 'chain_id': 'cid-filter',
                   'step_index': 1, 'choices': []},
                  {'text': 'weak step', 'verdict': 'weak', 'chain_id': 'cid-filter',
                   'step_index': 2, 'choices': [_choice('demo_weak')]},
                  {'text': 'agent step', 'verdict': 'agent', 'agent': True,
                   'chain_id': 'cid-filter', 'step_index': 3, 'choices': []}]}
    assert tool_find_choices_pending_save(session, record)
    assert tool_find_choices_close(session) == 'none_fit'
    rows = tool_missing_load()
    assert [row['step'] for row in rows] == ['weak step']
    assert rows[0].get('chain_id') == 'cid-filter' and rows[0].get('step_index') == 2


def test_a_later_run_inside_the_window_links_as_used_after_pick(env):
    """A none_fit keeps a bounded link window; a later offered run overrides it with its rank."""
    _pending(env, search_id='sid-late')
    first = _choice()
    second = dict(_choice('demo_other'), label='demo_other', tool='demo_.demo_other',
                  run='cct demo_.demo_other')
    record = {'t': time.time(), 'session': 's-1', 'cwd': str(env), 'kind': 'flat',
              'query': 'demo tool choice', 'search_id': 'sid-late',
              'choices': [first, second],
              'steps': [{'text': 'demo tool choice', 'choices': [first, second],
                         'ambiguous': False}]}
    assert tool_find_choices_pending_save('s-1', record)
    assert tool_find_choices_close('s-1') == 'none_fit'
    assert tool_find_choices_pending_load('s-1') is None
    assert choices.tool_find_choices_link_load('s-1') is not None
    assert tool_find_choices_capture('s-1', ['demo_.demo_other']) == 'used_after_pick'
    assert choices.tool_find_choices_link_load('s-1') is None
    events = [e for e in clacoto_journal_load(kind='find.choice')
              if (e.get('payload') or {}).get('search_id') == 'sid-late']
    assert [e['payload']['outcome'] for e in events] == ['none_fit', 'used_after_pick']
    used = events[-1]['payload']
    assert used['rank'] == 2 and used['picked_from_list'] is True and used['rank_1'] is False
    assert 'none_fit' in used['note'] and used['overrides'] == 'none_fit'
    assert used['run_name'] == 'demo_.demo_other'
    effective = choices.tool_find_choices_journal_outcomes(clacoto_journal_load())
    assert effective['sid-late']['outcome'] == 'used_after_pick'
    assert effective['sid-late']['rank'] == 2
    memory = store.outcome_store_local_load(env, outcome_intent_id('demo tool choice'))
    assert memory and memory.get('record', {}).get('do') == ['cct demo_.demo_other']


def test_a_later_run_outside_the_link_window_does_not_link(env, monkeypatch):
    """The minute bound closes the window: a run after it keeps the none_fit outcome."""
    monkeypatch.setenv('CLACOTO_SEARCH_CHOICE_LINK_MINUTES', '1')
    record = {'t': time.time() - 120, 'session': 's-1', 'cwd': str(env), 'kind': 'flat',
              'query': 'demo tool choice', 'search_id': 'sid-old',
              'choices': [_choice()],
              'steps': [{'text': 'demo tool choice', 'choices': [_choice()]}]}
    assert tool_find_choices_pending_save('s-1', record)
    assert tool_find_choices_close('s-1') == 'none_fit'
    assert tool_find_choices_capture('s-1', ['demo_.demo_do']) == ''
    events = [e for e in clacoto_journal_load(kind='find.choice')
              if (e.get('payload') or {}).get('search_id') == 'sid-old']
    assert [e['payload']['outcome'] for e in events] == ['none_fit']


def test_a_later_run_in_another_session_does_not_link(env):
    """The link window belongs to one session; another session's run leaves none_fit alone."""
    _pending(env, session='s-1', search_id='sid-one')
    assert tool_find_choices_close('s-1') == 'none_fit'
    assert tool_find_choices_capture('s-2', ['demo_.demo_do']) == ''
    events = [e for e in clacoto_journal_load(kind='find.choice')
              if (e.get('payload') or {}).get('search_id') == 'sid-one']
    assert [e['payload']['outcome'] for e in events] == ['none_fit']


def test_the_call_limit_and_next_find_close_the_link_window(env, monkeypatch):
    """Unrelated calls spend the M-call budget; a new find closes the window immediately."""
    monkeypatch.setenv('CLACOTO_SEARCH_CHOICE_LINK_CALLS', '2')
    _pending(env, search_id='sid-calls')
    assert tool_find_choices_close('s-1') == 'none_fit'
    assert tool_find_choices_capture('s-1', ['demo_.other']) == ''
    assert choices.tool_find_choices_link_load('s-1') is not None
    assert tool_find_choices_capture('s-1', ['demo_.other2']) == ''
    assert choices.tool_find_choices_link_load('s-1') is None
    assert tool_find_choices_capture('s-1', ['demo_.demo_do']) == ''
    monkeypatch.setenv('CLACOTO_SEARCH_CHOICE_LINK_CALLS', '5')
    _pending(env, search_id='sid-next')
    assert tool_find_choices_close('s-1') == 'none_fit'
    assert not tool_find_choices_pending_save('s-1', {
        't': time.time(), 'session': 's-1', 'cwd': str(env), 'kind': 'flat',
        'query': 'next search', 'search_id': 'sid-new', 'choices': []})
    assert choices.tool_find_choices_link_load('s-1') is None
    assert tool_find_choices_capture('s-1', ['demo_.demo_do']) == ''


def test_cct_module_capture_and_usage_hook_route(env):
    """`cct <module>` is read as a listed choice, not just a normal tool run."""
    assert tool_usage_bash_cct_modules('cd /tmp && cct demo_.demo_do --x') == ['demo_.demo_do']
    _pending(env, session='s-2')
    from clacoto.tool_.tool_usage_bash import tool_usage_bash_log
    tool_usage_bash_log({'session_id': 's-2', 'cwd': str(env),
                         'tool_input': {'command': 'cct demo_.demo_do'}})
    events = [e for e in clacoto_journal_load(kind='find.choice')
              if (e.get('payload') or {}).get('outcome') == 'chosen:demo_.demo_do']
    assert events


def test_search_path_makes_no_model_subprocess_or_network_call(env, monkeypatch):
    """The agent is the only reranker: a search decision never spawns or calls a model."""
    def refuse(*_args, **_kwargs):
        raise AssertionError('the search path made a model subprocess/network call')
    monkeypatch.setattr(subprocess, 'Popen', refuse)
    monkeypatch.setattr(subprocess, 'run', refuse)
    monkeypatch.setattr(urllib.request, 'urlopen', refuse)
    monkeypatch.setattr(socket, 'socket', refuse)

    plan = tool_find_choices_plan('demo tool', [_hit('a', 10.0), _hit('b', 9.0)], verdict='weak')
    assert plan['choices']
    from clacoto.tool_ import tool_find_journal as journal
    assert journal.tool_find_journal_flat('demo tool', [_hit('a', 10.0)],
                                          path=str(Path(os.environ['TOOL_FIND_JOURNAL_FILE'])))
    root = Path(__file__).resolve().parents[3]
    sources = [root / 'src/clacoto/tool_/tool_find.py',
               root / 'src/clacoto/tool_/tool_find_steps.py',
               root / 'src/clacoto/tool_/tool_find_project.py',
               root / 'src/clacoto/tool_/tool_find_semantic.py',
               root / 'src/clacoto/tool_/tool_find_journal.py',
               root / 'src/clacoto/tool_/tool_find_choices.py',
               root / 'src/clacoto/tool_/recipe/tool_recipe_search.py',
               root / 'src/clacoto/hook_/claude_hook/claude_hook_recipe_show.py']
    for source in sources:
        text = source.read_text(encoding='utf-8')
        assert 'ai_llm_rerank' not in text, source
        assert 'import subprocess' not in text and 'from subprocess' not in text, source
        assert 'urlopen' not in text, source


def _hit(name, weight, summary='Useful tool.'):
    return {'name': name, 'weight': weight, 'kind': 'func', 'where': f'src/demo_/{name}.py',
            'summary': summary, 'run': f'cct demo_.{name}'}


def _choice(name='demo_do'):
    return {'name': name, 'label': name, 'tool': f'demo_.{name}', 'where': f'src/demo_/{name}.py',
            'summary': 'Demo tool.', 'run': f'cct demo_.{name}'}


def _pending(root, session='s-1', search_id='sid-1', query='demo tool choice'):
    record = {'t': time.time(), 'session': session, 'cwd': str(root), 'kind': 'flat',
              'query': query, 'search_id': search_id, 'choices': [_choice()],
              'steps': [{'text': query, 'choices': [_choice()], 'ambiguous': False}]}
    assert tool_find_choices_pending_save(session, record)
