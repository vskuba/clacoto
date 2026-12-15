"""Tests for the `UserPromptSubmit` hook: the `t ` prefix — a session name, not a task for the model.

The message parsing is real, the state stands in: live session tables and caches are not touched.
"""
import io
import json
import sys

from claude_hook import claude_hook_session_name as gate


def test_prefix_names_the_session():
    assert gate.claude_hook_session_name_match('t Links in the status line') == 'Links in the status line'
    assert gate.claude_hook_session_name_match('  t   Trimmed   ') == 'Trimmed'


def test_capital_t_and_plain_words_are_not_names():
    # A capital "T" — an ordinary start of a phrase; `task` — a word, not a prefix.
    for prompt in ('To the moon', 'T Name', 'task runner', 'this t test', 'test t'):
        assert gate.claude_hook_session_name_match(prompt) == ''


def test_name_must_be_a_single_non_empty_line():
    assert gate.claude_hook_session_name_match('t Name\nsecond line') == ''
    assert gate.claude_hook_session_name_match('t') == ''
    assert gate.claude_hook_session_name_match('t ') == ''
    assert gate.claude_hook_session_name_match('') == ''
    assert gate.claude_hook_session_name_match(None) == ''


def test_name_longer_than_the_limit_is_not_a_name():
    assert gate.claude_hook_session_name_match('t ' + 'a' * 120) == 'a' * 120
    assert gate.claude_hook_session_name_match('t ' + 'a' * 121) == ''


def test_name_command_blocks_the_prompt_and_is_remembered(monkeypatch, capsys):
    code, out, err, calls = _main(monkeypatch, capsys, json.dumps({'prompt': 't My project', 'session_id': 'x'}))
    assert code == 0 and err == ''
    assert json.loads(out) == {'decision': 'block', 'reason': 'Session name: "My project"'}
    assert calls == [('seen', 'x', 777), ('set', 'My project', 'x', 777)]


def test_plain_prompt_passes_to_the_model_and_marks_the_session_seen(monkeypatch, capsys):
    code, out, err, calls = _main(monkeypatch, capsys, json.dumps({'prompt': 'Gather the report', 'session_id': 'x'}))
    assert code == 0 and out == '' and err == ''
    assert calls == [('seen', 'x', 777)]                         # "Ready" cleared, no name


def test_too_long_name_goes_to_the_model_as_text(monkeypatch, capsys):
    code, out, err, calls = _main(monkeypatch, capsys, json.dumps({'prompt': 't ' + 'a' * 121, 'session_id': 'x'}))
    assert code == 0 and out == ''
    assert calls == [('seen', 'x', 777)]                         # set not called — it is text, not a name


def test_session_without_id_is_still_named(monkeypatch, capsys):
    code, out, err, calls = _main(monkeypatch, capsys, json.dumps({'prompt': 't Name'}))
    assert code == 0 and json.loads(out)['decision'] == 'block'
    assert ('set', 'Name', '', 777) in calls


def test_broken_json_passes_silently(monkeypatch, capsys):
    code, out, err, calls = _main(monkeypatch, capsys, 'not json')
    assert code == 0 and out == '' and err == ''
    assert calls == []                                          # a broken pipe — pass


def test_hook_breaks_and_the_prompt_still_passes(monkeypatch, capsys):
    """Own breakage is not a checkpoint: the message goes to the model, no block is printed."""
    code, out, err, calls = _main(monkeypatch, capsys, json.dumps({'prompt': 't Name', 'session_id': 'x'}),
                                 fail=OSError('out of disk space'))
    assert code == 0 and out == ''
    assert 'claude_hook_session_name' in err
    assert calls == []


def _main(monkeypatch, capsys, stdin, fail=None):
    """`main` on stand-in neighbours; returns the code, stdout, stderr, and the call journal."""
    calls = []
    monkeypatch.setattr(gate, 'claude_hook_claude_pid', lambda: 777)
    monkeypatch.setattr(gate, 'claude_session_ready_seen', lambda session, pid: calls.append(('seen', session, pid)))
    monkeypatch.setattr(gate, 'claude_session_name_set', lambda name, session, pid: calls.append(('set', name, session, pid)))
    if fail:
        monkeypatch.setattr(gate, 'claude_session_ready_seen', lambda session, pid: (_ for _ in ()).throw(fail))
    monkeypatch.setattr(sys, 'stdin', io.StringIO(stdin))
    code = gate.main()
    out, err = capsys.readouterr()
    return code, out, err, calls