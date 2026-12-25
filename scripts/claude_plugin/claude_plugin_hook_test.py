"""`claude_plugin_hook_test`: the route of one plugin hook — whether to call, what to call, what to return.

The route is the plugin's politeness: silent in a foreign project and where settings.json already
calls the same hook, one run of the core dispatcher per event, the block of a real gate passed
through, and every own breakage — a pass with a line in stderr, never a refusal. Since M3 the
arguments are the dispatcher's event targets; a retired group name runs nothing at all.

The home directory is replaced, `subprocess.run` is replaced: the tests install no venvs, do not
run gits and do not touch the real `~/.claude`.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from claude_plugin import claude_plugin_hook

# The two targets the retired groups `pre-write` and `pre-bash` gave their checks to.
PRE_WRITE = 'PreToolUse:Write|Edit|MultiEdit|NotebookEdit'
PRE_BASH = 'PreToolUse:Bash'


def test_hook_silent_in_foreign_project(tmp_path, monkeypatch):
    """A project without the layer marks — silently 0, the child process is never called."""
    calls = _spawner(monkeypatch, code=2)
    assert claude_plugin_hook.claude_plugin_hook_main(PRE_WRITE, stdin=_payload(tmp_path)) == 0
    assert calls == []


def test_hook_everywhere_by_env(tmp_path, monkeypatch):
    """`CLACOTO_PLUGIN_EVERYWHERE=1`: the checkpoint works without the layer too, with the python from CLACOTO_PLUGIN_PYTHON."""
    calls = _spawner(monkeypatch)
    monkeypatch.setenv('CLACOTO_PLUGIN_EVERYWHERE', '1')
    monkeypatch.setenv('CLACOTO_PLUGIN_PYTHON', sys.executable)
    foreign = tmp_path / 'foreign'
    foreign.mkdir()
    claude_plugin_hook.claude_plugin_hook_main(PRE_WRITE, _payload(foreign))
    assert calls == [[sys.executable, '-m', 'clacoto.clacoto.clacoto_hook', PRE_WRITE]]


def test_hook_everywhere_by_option(tmp_path, monkeypatch):
    """The userConfig `everywhere` answer (`CLAUDE_PLUGIN_OPTION_EVERYWHERE=true`) — the same, everywhere."""
    calls = _spawner(monkeypatch)
    monkeypatch.setenv('CLAUDE_PLUGIN_OPTION_EVERYWHERE', 'true')
    monkeypatch.setenv('CLAUDE_PLUGIN_OPTION_PYTHON', sys.executable)
    foreign = tmp_path / 'foreign-option'
    foreign.mkdir()
    claude_plugin_hook.claude_plugin_hook_main(PRE_WRITE, _payload(foreign))
    assert calls == [[sys.executable, '-m', 'clacoto.clacoto.clacoto_hook', PRE_WRITE]]


def test_hook_silent_when_registered_in_settings(tmp_path, monkeypatch):
    """The same hook is already in the project settings.local.json — the plugin stays silent (no dedup)."""
    root = _project(tmp_path)
    (root / '.claude').mkdir()
    (root / '.claude' / 'settings.local.json').write_text(json.dumps(
        {'hooks': {'PreToolUse': [{'matcher': 'Write|Edit|MultiEdit|NotebookEdit',
                                   'hooks': [{'type': 'command',
                                              'command': f'/proj/.venv/bin/python '
                                                         f'/proj/.clacoto/core/src/clacoto/clacoto/'
                                                         f'clacoto_hook.py \'{PRE_WRITE}\''}]}]}}),
        encoding='utf-8')
    calls = _spawner(monkeypatch, code=2)
    assert claude_plugin_hook.claude_plugin_hook_main(PRE_WRITE, stdin=_payload(root)) == 0
    assert calls == []


def test_hook_of_a_stale_group_entry_is_not_silenced(tmp_path, monkeypatch):
    """The settings still call the retired group route: it decides nothing, so the plugin route runs the checks.

    Search: plugin dedup stale group entry, retired dispatcher runs no checks
    """
    root = _project(tmp_path)
    (root / '.claude').mkdir()
    (root / '.claude' / 'settings.json').write_text(json.dumps(
        {'hooks': {'PreToolUse': [{'hooks': [{'type': 'command',
                                              'command': 'python3 /x/src/clacoto/hook_/claude_hook/'
                                                         'claude_hook_dispatch.py pre-write'}]}]}}),
        encoding='utf-8')
    monkeypatch.setenv('CLACOTO_PYTHON', sys.executable)
    calls = _spawner(monkeypatch)
    assert claude_plugin_hook.claude_plugin_hook_main(PRE_WRITE, stdin=_payload(root)) == 0
    assert calls == [[sys.executable, '-m', 'clacoto.clacoto.clacoto_hook', PRE_WRITE]]


def test_hook_silent_on_legacy_direct_call(tmp_path, monkeypatch):
    """The former entry — a direct call of the checkpoint file, the name the plugin is looking for — is recognized."""
    root = _project(tmp_path)
    (root / '.claude').mkdir()
    (root / '.claude' / 'settings.json').write_text(json.dumps(
        {'hooks': {'PreToolUse': [{'hooks': [{'type': 'command',
                                              'command': 'python3 /x/claude_/hook/'
                                                         'claude_hook_gate_find_first.py'}]}]}}),
        encoding='utf-8')
    calls = _spawner(monkeypatch, code=2)
    assert claude_plugin_hook.claude_plugin_hook_main('src/clacoto/hook_/claude_hook/gate/'
                                                      'claude_hook_gate_find_first.py',
                                                      stdin=_payload(root)) == 0
    assert calls == []


def test_hook_calls_dispatcher_once_and_passes_block(tmp_path, monkeypatch):
    """A fresh project of the layer: an event target — one run of the core dispatcher, its 2 passes as a block."""
    root = _project(tmp_path)
    monkeypatch.setenv('CLACOTO_PYTHON', sys.executable)   # the dispatcher needs a python with dependencies
    calls = _spawner(monkeypatch, code=2)
    assert claude_plugin_hook.claude_plugin_hook_main(PRE_BASH, stdin=_payload(root, 'Bash')) == 2
    assert calls == [[sys.executable, '-m', 'clacoto.clacoto.clacoto_hook', PRE_BASH]]


def test_hook_of_a_retired_group_runs_nothing(tmp_path, monkeypatch):
    """A stale hooks.json of an old plugin calls a group name — silence: the checks live in the dispatcher now.

    Search: retired group argument runs nothing, stale plugin hooks.json entry
    """
    root = _project(tmp_path)
    monkeypatch.setenv('CLACOTO_PYTHON', sys.executable)
    calls = _spawner(monkeypatch, code=2)
    assert claude_plugin_hook.claude_plugin_hook_main('pre-bash', stdin=_payload(root, 'Bash')) == 0
    assert calls == []


def test_hook_standalone_error_is_not_a_block(tmp_path, monkeypatch):
    """The hook fell not on a block (code 1) — a pass with a line, not a refusal of the tool."""
    root = _project(tmp_path)
    _spawner(monkeypatch, code=1)
    assert claude_plugin_hook.claude_plugin_hook_main(
        'claude_/hook/claude_hook_tool_usage.py', stdin=_payload(root)) == 0


def test_hook_broken_input_is_silent(tmp_path, monkeypatch):
    """Unparseable stdin — 0: the session is not broken by the plugin hook."""
    calls = _spawner(monkeypatch)
    assert claude_plugin_hook.claude_plugin_hook_main(PRE_WRITE, stdin=b'{deficit') == 0
    assert calls == []


def test_hook_behind_venv_degrades_with_one_line(tmp_path, monkeypatch, capsys):
    """A plugin venv that cannot sync: one clear line with the fix hint, no child, no traceback."""
    root = _project(tmp_path)
    data = tmp_path / 'data'
    py = data / 'venv' / 'bin' / 'python'
    py.parent.mkdir(parents=True)
    py.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    py.chmod(0o755)
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(data))
    monkeypatch.setenv('CLACOTO_PYTHON', str(py))
    monkeypatch.setattr(claude_plugin_hook, 'claude_plugin_venv_ensure',
                        lambda *a, **kw: {'ok': False, 'action': 'failed', 'stamp': 'x',
                                          'line': 'clacoto layer: the plugin venv is behind '
                                                  '— fix: run `cct deploy_.deploy_ship <repo> '
                                                  '--update`', 'error': 'x'})
    calls = _spawner(monkeypatch)
    assert claude_plugin_hook.claude_plugin_hook_main(PRE_WRITE, stdin=_payload(root)) == 0
    assert calls == []
    err = capsys.readouterr().err
    assert '--update' in err and 'pip install' not in err
    assert 'Traceback' not in err


def test_hook_child_import_traceback_becomes_one_line(tmp_path, monkeypatch, capsys):
    """A child import traceback (venv behind) is replaced by the one-line hint, spoken once."""
    root = _project(tmp_path)
    monkeypatch.setenv('CLACOTO_PYTHON', sys.executable)
    monkeypatch.setenv('CLAUDE_PLUGIN_DATA', str(tmp_path / 'data'))
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=1, stdout='', stderr=(
            'Traceback (most recent call last):\n'
            "  File \"x.py\", line 1, in <module>\n"
            "ModuleNotFoundError: No module named 'clacoto_tools'\n"))

    monkeypatch.setattr(claude_plugin_hook, 'subprocess',
                        SimpleNamespace(run=fake, DEVNULL=None, PIPE=None, STDOUT=None))
    assert claude_plugin_hook.claude_plugin_hook_main(PRE_WRITE, stdin=_payload(root)) == 0
    err = capsys.readouterr().err
    assert '--update' in err and 'pip install' not in err
    assert 'Traceback' not in err
    assert calls
    assert claude_plugin_hook.claude_plugin_hook_main(PRE_WRITE, stdin=_payload(root)) == 0
    assert capsys.readouterr().err == ''


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    """Replaced home and no machine variables: the layout is the same everywhere."""
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.delenv('CLAUDE_PLUGIN_DATA', raising=False)
    monkeypatch.delenv('CLACOTO_PYTHON', raising=False)
    monkeypatch.delenv('PROJECT_AI_PYTHON', raising=False)
    monkeypatch.delenv('CLACOTO_PLUGIN_EVERYWHERE', raising=False)
    monkeypatch.delenv('CLACOTO_PLUGIN_PYTHON', raising=False)
    monkeypatch.delenv('CLAUDE_PLUGIN_OPTION_EVERYWHERE', raising=False)
    monkeypatch.delenv('CLAUDE_PLUGIN_OPTION_PYTHON', raising=False)
    monkeypatch.delenv('CLAUDE_PLUGIN_OPTION_DESIGN_REVIEW', raising=False)


def _project(tmp_path, name='acme'):
    """A Clacoto project: a directory with `.clacoto/` (git is not needed for recognition — the cwd itself)."""
    root = tmp_path / name
    (root / '.clacoto').mkdir(parents=True)
    return root


def _payload(root, tool='Write'):
    """The hook input with the project cwd — the JSON that Claude Code writes to stdin."""
    return json.dumps({'cwd': str(root), 'tool_name': tool,
                       'tool_input': {'file_path': str(root / 'a.py')}}).encode()


def _spawner(monkeypatch, code=0):
    """Replacement of the child-process launch: the list of calls and a preset code."""
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=code, stdout='', stderr='')

    monkeypatch.setattr(claude_plugin_hook, 'subprocess',
                        SimpleNamespace(run=fake, DEVNULL=None, PIPE=None, STDOUT=None))
    return calls


def _every(monkeypatch, capsys, event, root, answer, said='', py=None):
    """One whole event through the launcher: the project, the hint and the answer are given."""
    import claude_plugin.claude_plugin_session as session
    from clacoto.clacoto import clacoto_hook_event
    monkeypatch.setattr(claude_plugin_hook, 'claude_plugin_launcher_project', lambda cwd: root)
    monkeypatch.setattr(claude_plugin_hook, 'claude_plugin_launcher_everywhere', lambda: False)
    monkeypatch.setattr(claude_plugin_hook, '_python_of',
                        lambda root, need_deps, whole_event=False: py or sys.executable)
    monkeypatch.setattr(session, 'claude_plugin_session_say', lambda cwd, payload: said)
    monkeypatch.setattr(clacoto_hook_event, 'clacoto_hook_event_run', lambda *_: answer)
    payload = json.dumps({'hook_event_name': event, 'cwd': '/x'}).encode()
    assert claude_plugin_hook.claude_plugin_hook_main(f'every:{event}', payload) == 0
    out = capsys.readouterr().out
    return json.loads(out) if out else {}


def test_the_session_hint_stands_before_the_checks(monkeypatch, capsys, tmp_path):
    answer = {'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': 'add-on'}}
    got = _every(monkeypatch, capsys, 'SessionStart', tmp_path, answer, said='hint')
    assert got == {'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': 'hint\nadd-on'}}


def test_a_foreign_project_hears_the_hint_and_no_checks(monkeypatch, capsys):
    answer = {'systemMessage': 'must not be said'}
    got = _every(monkeypatch, capsys, 'SessionStart', None, answer, said='hint')
    assert got['hookSpecificOutput']['additionalContext'] == 'hint' and 'systemMessage' not in got
    assert _every(monkeypatch, capsys, 'Stop', None, answer) == {}


def test_another_interpreter_answers_through_one_child(monkeypatch, capsys, tmp_path):
    asked = []

    def child(argv, payload, stdout=None):
        asked.append(argv[1:])
        return 0, b'{"systemMessage": "from the child"}'
    monkeypatch.setattr(claude_plugin_hook, '_child_run', child)
    got = _every(monkeypatch, capsys, 'Stop', tmp_path, {}, py='/other/venv/bin/python')
    assert got == {'systemMessage': 'from the child'}
    assert asked == [['-m', 'clacoto.clacoto.clacoto_hook', 'every:Stop', f'--project={tmp_path}']]
