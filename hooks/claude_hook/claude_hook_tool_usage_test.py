"""Tests for the `PostToolUse` hook on Bash: tool runs from the command — into the journal, the turn is not held.

The command parsing is real, the journal itself stands in: no stats files are written, `PATH`
and the live layer for checking the project name are not needed — the project is a temporary directory.
"""
import io
import json
import sys

from claude_hook import claude_hook_tool_usage as gate
from clacoto.tool_ import tool_usage_bash


def _journal(monkeypatch):
    """The journal — a list in the test: visible exactly what and in what order was recorded."""
    events = []

    def log(kind, project, path='', **fields):
        events.append((kind, project, fields))
        return True

    monkeypatch.setattr(tool_usage_bash, 'tool_usage_log', log)
    return events


def test_module_cli_from_the_command_reaches_the_journal(monkeypatch, tmp_path):
    project = tmp_path / 'proj'
    (project / 'ns_').mkdir(parents=True)
    (project / 'ns_' / 'ns_mod.py').write_text('')
    events = _journal(monkeypatch)
    data = {'session_id': 's-9', 'cwd': str(project), 'tool_name': 'Bash',
            'tool_input': {'command': 'PYTHONPATH=. python3 -m ns_.ns_mod --flag'}}

    assert gate.claude_hook_tool_usage_check(data) == ''          # the hook never holds the turn
    assert events == [('run', 'proj', {'name': 'ns_.ns_mod', 'via': 'cli', 'src': 'bash', 'session': 's-9'})]


def test_plain_shell_and_stdlib_write_nothing(monkeypatch):
    events = _journal(monkeypatch)
    command = 'ls -la | wc -l && python3 -m json.tool x.json && python -m pytest -q'

    assert gate.claude_hook_tool_usage_check({'tool_input': {'command': command}}) == ''
    assert gate.claude_hook_tool_usage_check({'tool_input': {}}) == ''    # no command — nothing to write
    assert events == []


def test_self_logging_modules_are_not_double_counted(monkeypatch):
    """`tool_find` writes the journal itself; a hook that counted it a second time spoils the stats."""
    events = _journal(monkeypatch)
    gate.claude_hook_tool_usage_check({'tool_input': {'command': 'python -m tool_.tool_find "capture the screen"'}})
    assert events == []


def test_check_passes_the_data_through_and_returns_no_notes(monkeypatch):
    seen = []
    monkeypatch.setattr(gate, 'tool_usage_bash_log', lambda data: seen.append(data))
    data = {'session_id': 's', 'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}

    assert gate.claude_hook_tool_usage_check(data) == ''
    assert seen == [data]


def test_broken_journal_never_holds_the_call(monkeypatch, capsys):
    """Own breakage by contract — a pass with text in stderr, not a cancelled call."""
    def boom(data):
        raise OSError('out of disk space')

    monkeypatch.setattr(gate, 'tool_usage_bash_log', boom)
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'ls'}})))

    assert gate.claude_hook_run(('Bash', 'bash'), gate.claude_hook_tool_usage_check) == 0
    assert 'gate failed, call allowed' in capsys.readouterr().err


def test_hook_fires_on_both_harness_spellings_of_the_tool(monkeypatch):
    """Another harness calls the tool in lower case: `bash` — also our call."""
    seen = []
    monkeypatch.setattr(gate, 'tool_usage_bash_log', lambda data: seen.append(data['tool_input']['command']))
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps({'tool_name': 'bash', 'tool_input': {'command': 'ls'}})))

    assert gate.claude_hook_run(('Bash', 'bash'), gate.claude_hook_tool_usage_check) == 0
    assert seen == ['ls']


def test_other_tools_are_skipped_without_touching_the_journal(monkeypatch):
    seen = []
    monkeypatch.setattr(gate, 'tool_usage_bash_log', lambda data: seen.append(data))
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps({'tool_name': 'Write', 'tool_input': {'command': 'ls'}})))

    assert gate.claude_hook_run(('Bash', 'bash'), gate.claude_hook_tool_usage_check) == 0
    assert seen == []