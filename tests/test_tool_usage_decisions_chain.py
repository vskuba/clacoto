"""A repeated chain that cannot be saved as a recipe becomes a `create` decision.

Search: chain decision tests, repeated chain new tool, create_chain_days threshold.

Generic tool names only; a fixed clock so the days are deterministic. The chain runs in one
session on purpose: the days are its threshold, one session repeating it is enough.
"""
import json
import os

from clacoto_tools.config_.config_setting import config_setting_set
from clacoto.tool_.recipe.tool_recipe_candidates import (
    tool_recipe_candidates_forgotten, tool_recipe_candidates_id, tool_recipe_candidates_task)
from clacoto.tool_.tool_stats_recipes import tool_stats_recipes_chain_rows
from clacoto.tool_.tool_usage_decisions import (
    tool_usage_decisions, tool_usage_decisions_decide, tool_usage_decisions_state_load,
    tool_usage_decisions_task)

NOW = 1_900_000_000
DAY = 86400
CWD = '/home/x/proj'  # a non-synthetic stand-in folder, like the recipes chain tests
CHAIN = ['fake_.alpha', 'fake_.beta']


def test_chain_on_five_days_becomes_a_create_decision_one_session():
    """Five days in one session is a create decision; its id is stable from the chain id."""
    report = _report(_chain_events(5))
    (decision,) = _chain_decisions(report)
    assert decision['kind'] == 'create'
    assert decision['title'] == tool_recipe_candidates_task(CHAIN)
    assert decision['query'] == decision['title']
    assert decision['occurrences'] == 5 and decision['sessions'] == 1 and decision['days'] == 5
    assert decision['chain_id'] == tool_recipe_candidates_id(CHAIN)
    assert decision['chain_tools'] == CHAIN
    assert len(decision['id']) == 12
    chain = decision['evidence']['chain'][0]
    assert chain['tools'] == CHAIN and len(chain['by_day']) == 5
    assert sorted(chain['by_day'].values()) == [1, 1, 1, 1, 1]
    again = _report(_chain_events(5))
    assert _chain_decisions(again)[0]['id'] == decision['id']


def test_chain_on_four_days_stays_a_recipe_candidate():
    """One day short of the threshold there is no decision yet."""
    assert _chain_decisions(_report(_chain_events(4))) == []
    assert tool_stats_recipes_chain_rows(_chain_events(4), NOW) == []


def test_chain_threshold_follows_the_setting():
    """Changing `loop.create_chain_days` moves the line: three days is enough at N=3, not at N=5."""
    assert config_setting_set({'loop.create_chain_days': 3})['ok']
    assert len(_chain_decisions(_report(_chain_events(3)))) == 1
    assert config_setting_set({'loop.create_chain_days': 5})['ok']
    assert _chain_decisions(_report(_chain_events(3))) == []


def test_chain_whose_steps_resolve_is_no_decision(monkeypatch):
    """A chain that resolves to file:function saves as a recipe; it is not a new tool."""
    import clacoto.tool_.tool_stats_recipes as recipes_mod

    monkeypatch.setattr(
        recipes_mod, 'tool_recipe_candidates_resolve_refs',
        lambda tools, root='', catalog=None: (
            [f'fake_/{tool.rpartition(".")[2]}.py:{tool.rpartition(".")[2]}' for tool in tools],
            True))
    assert tool_stats_recipes_chain_rows(_chain_events(5), NOW) == []


def test_a_run_of_a_removed_tool_does_not_split_the_chain(monkeypatch):
    """The report drops runs of tools nobody owns; the decision reads the same runs, so the chain keeps its id."""
    from clacoto.tool_ import tool_stats

    monkeypatch.setattr(tool_stats, '_tool_stats_project_tools', lambda: {tool: '/p' for tool in CHAIN})
    events = []
    for event in _chain_events(5):
        if event.get('name') == CHAIN[0]:
            events.append({**event, 't': event['t'] - 5, 'name': 'gone_.removed_tool'})
        events.append(event)
    (row,) = tool_stats_recipes_chain_rows(events, NOW)
    assert row['tools'] == CHAIN and row['id'] == tool_recipe_candidates_id(CHAIN)


def test_a_wrapper_without_public_functions_is_a_tool_of_its_project(tmp_path, monkeypatch):
    """A file that only starts another command is run like any tool, so its runs are counted; a helper is not one."""
    from clacoto.tool_ import tool_stats

    folder = tmp_path / '.clacoto' / 'tools' / 'mail_'
    folder.mkdir(parents=True)
    (folder / 'mail_env.py').write_text("def _main():\n    return 0\n\n\nif __name__ == '__main__':\n    _main()\n")
    (folder / 'mail_parts.py').write_text('PARTS = 1\n')
    monkeypatch.setattr(tool_stats, '_tool_stats_project_roots', lambda: [{'root': str(tmp_path)}])
    assert tool_stats._tool_stats_project_tools() == {'mail_.mail_env': str(tmp_path)}
    run = {'t': NOW, 'kind': 'run', 'name': 'mail_.mail_env', 'cwd': str(tmp_path)}
    assert tool_stats.tool_stats_owned_runs([run])[0] == [run]


def test_chain_task_names_the_chain_for_the_agent():
    """The task text names the chain of tools that ran, so the agent joins it into one command."""
    (decision,) = _chain_decisions(_report(_chain_events(5)))
    text = tool_usage_decisions_task(decision)
    assert 'Chain that ran: fake_.alpha → fake_.beta' in text
    assert 'Join the chain into one command' in text
    assert '5 times on 5 different days' in text


def test_done_answer_takes_the_chain_out_of_the_recipes(tmp_path):
    """`done` settles the decision and dismisses the chain; it never becomes a decision again."""
    state_file = str(tmp_path / 'decisions.json')
    (decision,) = _chain_decisions(_report(_chain_events(5)))
    assert tool_usage_decisions_decide(decision['id'], 'done', note='chain written',
                                       path=state_file,
                                       report=_report(_chain_events(5), clear=False), now=NOW)['ok']
    state = tool_usage_decisions_state_load(state_file)
    rebuilt = _report(_chain_events(5), clear=False, state=state)
    assert _chain_decisions(rebuilt) == []
    assert any(d['id'] == decision['id'] for d in rebuilt['settled'])
    assert tool_recipe_candidates_forgotten('', decision['title'], decision['chain_id'])


def test_reject_answer_takes_the_chain_out_of_the_recipes(tmp_path):
    """`reject` answers the decision and dismisses the chain the same way."""
    state_file = str(tmp_path / 'decisions.json')
    (decision,) = _chain_decisions(_report(_chain_events(5)))
    assert tool_usage_decisions_decide(decision['id'], 'reject', note='not needed',
                                       path=state_file,
                                       report=_report(_chain_events(5), clear=False), now=NOW)['ok']
    state = tool_usage_decisions_state_load(state_file)
    rebuilt = _report(_chain_events(5), clear=False, state=state)
    assert _chain_decisions(rebuilt) == []
    assert any(d['id'] == decision['id'] for d in rebuilt['rejected'])
    assert tool_recipe_candidates_forgotten('', decision['title'], decision['chain_id'])


def test_saved_chain_is_no_decision(tmp_path):
    """A chain that was saved as a recipe is not a decision either."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    os.makedirs(proj / '.recipe', exist_ok=True)
    recipe = {'id': 'cand-' + tool_recipe_candidates_id(CHAIN), 'task': 'alpha then beta',
              'phrases': [],
              'steps': [{'text': 'alpha', 'fn': 'fake_/fake_alpha.py:fake_alpha'},
                        {'text': 'beta', 'fn': 'fake_/fake_beta.py:fake_beta'}],
              'why': 'order', 'why_text': 'repeated', 'added': '2030-03-17'}
    with open(proj / '.recipe' / 'fake_.jsonl', 'w', encoding='utf-8') as handle:
        handle.write(json.dumps(recipe) + '\n')
    events = []
    for day in range(5):
        for offset, name in ((1000, CHAIN[0]), (900, CHAIN[1])):
            events.append({'t': NOW - day * DAY - offset, 'kind': 'run', 'session': 's1',
                           'project': 'proj', 'cwd': str(proj), 'name': name, 'rc': 0,
                           'sec': 0.1})
    assert tool_stats_recipes_chain_rows(events, NOW, root=str(proj)) == []


def test_chain_decision_in_a_project_scope():
    """The chain decision names the project bucket its chain ran in; a scope keeps only its own."""
    from clacoto.tool_.tool_stats_retro import _retro_scope_report

    report = _report(_chain_events(5))
    (decision,) = _chain_decisions(report)
    assert decision['project_names'] == ['Other']
    assert _chain_decisions(_retro_scope_report(report, 'Other')) != []
    assert _chain_decisions(_retro_scope_report(report, 'proj')) == []


def _chain_events(days: int, session: str = 's1') -> list:
    """The same two-tool chain, once a day, `days` different days, in one session."""
    events = []
    for day in range(days):
        events.append({'t': NOW - day * DAY - 1000, 'kind': 'run', 'session': session,
                       'project': 'proj', 'cwd': CWD, 'name': CHAIN[0], 'rc': 0, 'sec': 0.1})
        events.append({'t': NOW - day * DAY - 900, 'kind': 'run', 'session': session,
                       'project': 'proj', 'cwd': CWD, 'name': CHAIN[1], 'rc': 0, 'sec': 0.1})
    return events


def _report(events, clear: bool = True, **kw):
    kw.setdefault('now', NOW)
    kw.setdefault('days', 0)
    # The machine-wide dismiss answers live at an import-time HOME: a `done` in one test
    # would dismiss the chain for the next, so every fresh report starts un-dismissed —
    # unless a dismiss is meant to be read (the answer tests keep it).
    if clear:
        from clacoto.tool_.recipe.tool_recipe_candidates import tool_recipe_candidates_answers_path
        try:
            tool_recipe_candidates_answers_path().unlink()
        except FileNotFoundError:
            pass
    return tool_usage_decisions(events, [], [], kw.pop('state', {}), **kw)


def _chain_decisions(report: dict) -> list:
    return [d for d in report['decisions'] if d.get('chain_id')]


