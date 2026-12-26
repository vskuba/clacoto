"""Tests of the tool-loop answer path: yes, later, never, state, journal and CLI.

Search: tool loop answer tests, yes later never decision answer, loop.answer journal test.
"""
import json
import time

from clacoto.tool_ import tool_loop_answer as A
from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions,
                                                tool_usage_decisions_state_load)

NOW = time.time()
DAY = 86400


def test_yes_accepts_the_decision_and_returns_the_task(tmp_path, monkeypatch):
    """A yes answer records accept, journals loop.answer and prints the ready task text."""
    journal = _journal(monkeypatch, tmp_path)
    state_path = str(tmp_path / 'decisions.json')
    report = _report()
    decision = report['decisions'][0]
    result = A.tool_loop_answer(decision['id'], 'yes', report=report, path=state_path, now=NOW)
    assert result['ok'] and result['action'] == 'accept'
    assert 'Task: create' in result['task'] and decision['id'] in result['task']
    state = tool_usage_decisions_state_load(state_path)
    assert state[decision['id']]['action'] == 'accept'
    rows = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
    answer = next(row for row in rows if row['kind'] == 'loop.answer')
    assert answer['payload']['id'] == decision['id']
    assert answer['payload']['choice'] == 'yes'
    assert answer['payload']['action'] == 'accept'


def test_later_snoozes_for_the_configured_days(tmp_path, monkeypatch):
    """A later answer hides the decision until loop.answer_later_days have passed."""
    from clacoto_tools.config_.config_setting import config_setting_set
    _journal(monkeypatch, tmp_path)
    assert config_setting_set({'loop.answer_later_days': 3})['ok']
    state_path = str(tmp_path / 'decisions.json')
    report = _report()
    decision = report['decisions'][0]
    result = A.tool_loop_answer(decision['id'], 'later', report=report, path=state_path, now=NOW)
    assert result['ok'] and result['action'] == 'snooze' and result['days'] == 3
    state = tool_usage_decisions_state_load(state_path)
    hidden = _report(state=state, now=NOW + 2 * DAY)
    assert all(row['id'] != decision['id'] for row in hidden['decisions'])
    shown = _report(state=state, now=NOW + 3 * DAY)
    assert any(row['id'] == decision['id'] for row in shown['decisions'])


def test_never_suppresses_the_decision_for_good(tmp_path, monkeypatch):
    """A never answer rejects the decision; later evidence and time never bring it back."""
    _journal(monkeypatch, tmp_path)
    state_path = str(tmp_path / 'decisions.json')
    report = _report()
    decision = report['decisions'][0]
    result = A.tool_loop_answer(decision['id'], 'never', report=report, path=state_path, now=NOW)
    assert result['ok'] and result['action'] == 'reject'
    state = tool_usage_decisions_state_load(state_path)
    later = _report(state=state, now=NOW + 100 * DAY)
    assert all(row['id'] != decision['id'] for row in later['decisions'])
    assert state[decision['id']]['action'] == 'reject'


def test_cli_prints_the_answer_and_refuses_an_unknown_choice(tmp_path, monkeypatch, capsys):
    """The CLI records a valid answer and exits 2 on a bad answer word."""
    _journal(monkeypatch, tmp_path)
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(tmp_path / 'decisions.json'))
    report = _report()
    decision = report['decisions'][0]
    monkeypatch.setattr(A, 'tool_loop_answer_report', lambda root='.': report)
    assert A.tool_loop_answer_main([decision['id'], 'later']) == 0
    assert 'snoozed for 7 day(s)' in capsys.readouterr().out
    assert A.tool_loop_answer_main([decision['id'], 'maybe']) == 2
    assert 'yes|later|never' in capsys.readouterr().err
    assert A.tool_loop_answer(decision['id'], 'maybe')['ok'] is False


def test_an_answer_that_is_not_saved_names_the_file(tmp_path, monkeypatch):
    """A broken state file refuses the answer, says which file it is and stays as it was."""
    broken = tmp_path / 'decisions.json'
    broken.write_text('{ broken', encoding='utf-8')
    _journal(monkeypatch, tmp_path)
    result = A.tool_loop_answer('abc', 'never', report={'decisions': []}, path=str(broken),
                              cwd=str(tmp_path), project='shop')
    assert result['ok'] is False and str(broken) in result['error']
    assert broken.read_text(encoding='utf-8') == '{ broken'


def _events():
    return [{'t': NOW - 3 * DAY, 'kind': 'find', 'project': 'alpha', 'session': 's1',
             'cwd': '/tmp/alpha', 'query': 'send a fax to email', 'hits': [], 'n': 0,
             'best': 0.0, 'weak': True},
            {'t': NOW - 2 * DAY, 'kind': 'find', 'project': 'alpha', 'session': 's2',
             'cwd': '/tmp/alpha', 'query': 'fax to email', 'hits': [], 'n': 0,
             'best': 0.0, 'weak': True}]


def _report(state=None, now=NOW):
    return tool_usage_decisions(_events(), [], [], state, now=now, days=0,
                                search=lambda query, limit: [])


def _journal(monkeypatch, tmp_path):
    path = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(path))
    return path
