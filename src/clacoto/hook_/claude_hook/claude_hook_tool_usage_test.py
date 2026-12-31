"""Tests for the `PostToolUse` hook on Bash: tool runs from the command — into the journal, the turn is not held.

The command parsing is real, the journal itself stands in: no stats files are written, `PATH`
and the live layer for checking the project name are not needed — the project is a temporary
directory. The hook itself is a function of the event, so the tests hand over an event; the pipe,
the printed answer and the exit code are the plumbing's business — `claude_hook_test.py`.

Search: tool_usage hook journal a bash command, hook event test without an exception
"""
from clacoto.hook_.claude_hook import claude_hook_tool_usage as hook
from clacoto.hook_.claude_hook.claude_hook import claude_hook_cli
from clacoto.tool_ import tool_usage_bash


def test_module_cli_from_the_command_reaches_the_journal(monkeypatch, tmp_path):
    """A module run through `python -m` from the agent's command lands in the journal, one row."""
    project = tmp_path / 'proj'
    (project / 'ns_').mkdir(parents=True)
    (project / 'ns_' / 'ns_mod.py').write_text('')
    events = _journal(monkeypatch)
    event = {'session_id': 's-9', 'cwd': str(project), 'tool_name': 'Bash',
             'tool_input': {'command': 'PYTHONPATH=. python3 -m ns_.ns_mod --flag'}}

    assert hook.claude_hook_tool_usage(event) == {}              # a record has nothing to say back
    assert events == [('run', 'proj', {'name': 'ns_.ns_mod', 'via': 'cli', 'src': 'bash', 'session': 's-9', 'cwd': str(project)})]


def test_plain_shell_and_stdlib_write_nothing(monkeypatch):
    """`ls`, a stdlib module and a Write event hold no tool run — the journal stays empty."""
    events = _journal(monkeypatch)
    command = 'ls -la | wc -l && python3 -m json.tool x.json && python -m pytest -q'

    assert hook.claude_hook_tool_usage({'tool_input': {'command': command}}) == {}
    assert hook.claude_hook_tool_usage({'tool_input': {}}) == {}    # no command — nothing to write
    assert hook.claude_hook_tool_usage({'tool_name': 'Write', 'tool_input': {'file_path': 'a.py'}}) == {}
    assert events == []


def test_self_logging_modules_are_not_double_counted(monkeypatch):
    """`tool_find` writes the journal itself; a hook that counted it a second time spoils the stats."""
    events = _journal(monkeypatch)
    hook.claude_hook_tool_usage({'tool_input': {'command': 'python -m tool_.tool_find "capture the screen"'}})
    assert events == []


def test_the_event_is_handed_to_the_recorder_as_is(monkeypatch):
    """The hook holds no parsing of its own: the event goes to the core untouched."""
    seen = []
    monkeypatch.setattr(tool_usage_bash, 'tool_usage_bash_log', lambda event: seen.append(event))
    event = {'session_id': 's', 'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}

    assert hook.claude_hook_tool_usage(event) == {}
    assert seen == [event]


def test_broken_event_answers_without_an_exception(monkeypatch):
    """The shape's contract: an empty or a half-empty event is an answer, never a traceback.

    ⚠ An event that is not a mapping at all never reaches the function — the shim hands over an
    empty dict in its place (`claude_hook_test.py`), so here the breakage is missing keys.
    """
    _journal(monkeypatch)

    for event in ({}, {'tool_input': None}, {'tool_input': {'command': None}}, {'tool_input': {'command': 42}}):
        assert hook.claude_hook_tool_usage(event) == {}


def test_a_broken_journal_does_not_hold_the_call(monkeypatch, capsys):
    """Own breakage by contract — the shim makes it a pass with a line in stderr, not a cancelled call."""
    def boom(event, path=''):
        raise OSError('out of disk space')

    monkeypatch.setattr(tool_usage_bash, 'tool_usage_bash_log', boom)
    event = {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}

    assert claude_hook_cli(hook.claude_hook_tool_usage, hook.HOOK, event) == 0
    assert 'hook failed, call allowed' in capsys.readouterr().err


def test_the_card_says_what_the_wiring_says():
    """`HOOK` is the hook's own claim about where it hangs; the dispatcher's table is the truth.

    Two vocabularies agree here, not by accident: the card speaks the `hooks.json` way — a `gate`
    may stop the call, anything else only says something, and a recorder says nothing; the table
    speaks the way of the run, where a recorder is a `record` — silent, and the event row hangs
    the shows before it.
    """
    from clacoto.clacoto.clacoto_hook import CLACOTO_HOOK_CHECKS

    assert hook.HOOK['event'] == 'PostToolUse'
    assert hook.HOOK['matcher'] == 'Bash'
    assert hook.HOOK['kind'] == 'show'
    assert CLACOTO_HOOK_CHECKS['tool_usage']['kind'] == 'record'
    assert hook.HOOK['budget_ms'] == CLACOTO_HOOK_CHECKS['tool_usage']['budget_ms']


def test_the_recording_is_asked_to_skip_the_turn(monkeypatch):
    """The journal lesson (recon 2026-12-18): a median 286 ms inside the event ate the event
    budget and starved `recipe_show` — so the hook asks the core to record off the turn, and
    the ask itself is the hook's whole share of the waiting.

    Search: hook asks the core detached recording, recipe_show starved event budget
    """
    asked, here = [], []

    monkeypatch.setattr(tool_usage_bash, 'tool_usage_bash_detached', lambda event: asked.append(event) or True)
    monkeypatch.setattr(tool_usage_bash, 'tool_usage_bash_log', lambda event, path='': here.append(event))
    event = {'session_id': 's', 'tool_name': 'Bash', 'tool_input': {'command': 'ls'}}

    assert hook.claude_hook_tool_usage(event) == {}
    assert asked == [event] and not here            # the child took the journal; the hook answered


def test_a_declined_child_records_in_the_call(monkeypatch):
    """False from the core — tests, the valve off, a machine without fork — the line is
    written here, the old way: a slow record beats a silent one.
    """
    here = []

    monkeypatch.setattr(tool_usage_bash, 'tool_usage_bash_detached', lambda event: False)
    monkeypatch.setattr(tool_usage_bash, 'tool_usage_bash_log', lambda event, path='': here.append(event))

    assert hook.claude_hook_tool_usage({'tool_input': {'command': 'ls'}}) == {}
    assert here


def test_under_pytest_the_recording_never_leaves_the_process(monkeypatch):
    """The tests assert on what the call itself wrote into the journal — a child would race
    them and answer nothing; under pytest the recording is always in process."""
    here = []

    monkeypatch.setattr(tool_usage_bash.os, 'fork',
                        lambda: (_ for _ in ()).throw(AssertionError('forked in a test')))
    monkeypatch.setattr(tool_usage_bash, 'tool_usage_bash_log', lambda event, path='': here.append(event))

    assert hook.claude_hook_tool_usage({'tool_input': {'command': 'ls'}}) == {}   # the real guards, not mocked
    assert here


def _journal(monkeypatch):
    """The journal — a list in the test: visible exactly what and in what order was recorded.

    Patched in the core, not in the hook: the hook holds no core name of its own, that is the
    point of the shape (`docs/rule/pattern_hook.md`).
    """
    events = []

    def log(kind, project, path='', **fields):
        events.append((kind, project, fields))

        return True

    monkeypatch.setattr(tool_usage_bash, 'tool_usage_log', log)

    return events

