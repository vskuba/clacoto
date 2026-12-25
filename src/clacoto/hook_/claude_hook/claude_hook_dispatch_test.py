"""
Tests for the retired group dispatcher: a stale settings entry must pass, say once, decide nothing.

The group route itself — the order of its checks, "the first find cancels", one stumble does not
silence the group — lived here until M3 and is tested where it lives now, in
`src/clacoto/clacoto/clacoto_hook_test.py`. What is left of this file is the one promise a
retired route still owes: it must never be the reason a tool call fails.
"""
import json
import subprocess
import sys
from pathlib import Path

import clacoto.hook_.claude_hook.claude_hook_dispatch as dispatch

BASH = {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash',
        'tool_input': {'command': 'ls'}, 'cwd': '.'}


def test_notice_names_the_core_and_the_setup():
    """The one line says where the checks went and which command rewrites the entry."""
    said = dispatch.claude_hook_dispatch_notice('pre-bash')

    assert 'retired' in said and 'core dispatcher' in said
    assert 'setup --claude-hooks' in said


def test_a_stale_entry_passes_and_says_once(monkeypatch, capsys):
    """Code 0, nothing on stdout — a retired route may not forbid, and may not answer twice."""
    monkeypatch.setattr(sys, 'stdin', _Stdin())

    assert dispatch.claude_hook_dispatch_main(['pre-write']) == 0

    got = capsys.readouterr()

    assert got.out == ''
    assert 'retired' in got.err


def test_an_unknown_argument_also_passes(monkeypatch, capsys):
    """A hand-written argument that was never a group — the same pass, with the fact noted."""
    monkeypatch.setattr(sys, 'stdin', _Stdin())

    assert dispatch.claude_hook_dispatch_main(['bogus-group-zz']) == 0
    assert 'never a group' in capsys.readouterr().err


def test_an_argument_less_entry_passes_too(monkeypatch, capsys):
    """No argument at all: the entry cannot decide anything, so it says the line and lets go."""
    monkeypatch.setattr(sys, 'stdin', _Stdin())

    assert dispatch.claude_hook_dispatch_main([]) == 0
    assert 'retired' in capsys.readouterr().err


def test_live_run_of_a_stale_entry_decides_nothing():
    """Live, as a settings.json calls it: code 0, an empty stdout, no traceback — the call goes through."""
    got = subprocess.run([sys.executable, str(Path(dispatch.__file__)), 'pre-bash'],
                         input=json.dumps(BASH), capture_output=True, text=True, check=False)

    assert got.returncode == 0
    assert got.stdout == ''
    assert 'retired' in got.stderr
    assert 'Traceback' not in got.stderr


def test_the_notice_imports_no_check():
    """The stub is not a route: importing it must not drag a single check module in."""
    got = subprocess.run(
        [sys.executable, '-c',
         'import sys, pathlib;'
         'sys.path.insert(0, str(pathlib.Path(%r).parent.parent));'
         'import clacoto.hook_.claude_hook.claude_hook_dispatch as d;'
         'print(sorted(m for m in sys.modules if "gate" in m or "tool_usage" in m))'
         % dispatch.__file__],
        capture_output=True, text=True, check=False)

    assert got.returncode == 0, got.stderr
    assert got.stdout.strip() == '[]'


def test_retired_names_are_the_same_three_everywhere():
    """The launcher, the wiring check and the stub itself speak of the same three groups."""
    from claude_plugin.claude_plugin_launcher import CLAUDE_PLUGIN_LAUNCHER_RETIRED_GROUPS
    from clacoto.deploy_.deploy_hooks import DEPLOY_HOOKS_RETIRED_GROUPS
    from clacoto.project.project_setup import PROJECT_SETUP_RETIRED_GROUPS

    assert CLAUDE_PLUGIN_LAUNCHER_RETIRED_GROUPS == PROJECT_SETUP_RETIRED_GROUPS \
        == dispatch.CLAUDE_HOOK_DISPATCH_RETIRED == DEPLOY_HOOKS_RETIRED_GROUPS


class _Stdin:
    """A pipe with one event in it: the retired file reads it and asks nothing of the contents."""

    def __init__(self, payload=BASH):
        self.raw = json.dumps(payload).encode('utf-8')

    @property
    def buffer(self):
        return self

    def read(self):
        return self.raw
