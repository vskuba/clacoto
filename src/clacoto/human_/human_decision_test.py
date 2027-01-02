"""The `cct human_.human_decision` command: add, list, answer and their refusals.

Search: human_decision command tests, cct human decision tests, human decision CLI tests
"""
import pytest

import clacoto.human_.human_decision as human_decision


def test_add_passes_fields_and_reports_the_id(monkeypatch, capsys):
    """`--add` with why and recommendation calls the API function and prints its answer."""
    seen = {}

    def fake_add(what, why, recommendation, **kwargs):
        seen.update({'what': what, 'why': why, 'recommendation': recommendation, **kwargs})
        return {'ok': True, 'id': 'abc', 'error': '', 'duplicate': False}

    monkeypatch.setattr(human_decision, 'human_decision_add', fake_add)
    assert human_decision.human_decision_main(
        ['--add', 'Deploy?', '--why', 'A person must choose',
         '--recommendation', 'Ask first', '--project', 'demo']) == 0
    assert seen['what'] == 'Deploy?' and seen['project'] == 'demo'
    assert '"id": "abc"' in capsys.readouterr().out


def test_add_blank_why_fails(monkeypatch, capsys):
    """A blank why answers the server error and exits 1."""
    monkeypatch.setattr(human_decision, 'human_decision_add',
                        lambda *a, **k: {'ok': False, 'id': '', 'error': 'why is required'})
    assert human_decision.human_decision_main(
        ['--add', 'Deploy?', '--why', '', '--recommendation', 'Ask first']) == 1
    assert 'why is required' in capsys.readouterr().err


def test_list_open_answered_and_json(monkeypatch, capsys):
    """`--list` maps --open/--answered to a status and --json prints the rows as JSON."""
    seen = {}

    def fake_list(status='', **kwargs):
        seen['status'] = status
        return {'ok': True, 'questions': [
            {'id': 'q1', 'status': 'open', 'what': 'Deploy?'}], 'error': ''}

    monkeypatch.setattr(human_decision, 'human_decision_list', fake_list)
    assert human_decision.human_decision_main(['--list', '--open']) == 0
    assert seen['status'] == 'open'
    assert 'q1' in capsys.readouterr().out
    assert human_decision.human_decision_main(['--list', '--answered', '--json']) == 0
    assert seen['status'] == 'answered'
    assert '"id": "q1"' in capsys.readouterr().out
    assert human_decision.human_decision_main(['--list', '--open', '--answered']) == 1


def test_answer_yes_no_and_text(monkeypatch, capsys):
    """`--answer ID yes|no|"text"` calls the API function with the id and the answer."""
    seen = {}

    def fake_answer(id, answer, **kwargs):
        seen.update({'id': id, 'answer': answer})
        return {'ok': True, 'question': {'id': id, 'answer': answer}, 'error': ''}

    monkeypatch.setattr(human_decision, 'human_decision_answer', fake_answer)
    assert human_decision.human_decision_main(['--answer', 'q1', 'yes']) == 0
    assert seen == {'id': 'q1', 'answer': 'yes'}
    assert human_decision.human_decision_main(['--answer', 'q1', 'Use the short name']) == 0
    assert seen == {'id': 'q1', 'answer': 'Use the short name'}


def test_no_action_prints_help(monkeypatch, capsys):
    """No action prints help and exits 1."""
    assert human_decision.human_decision_main([]) == 1
    assert 'usage' in capsys.readouterr().err.lower()
