"""
Tests of the deploy gate (`claude_hook_gate_deploy`): the deploy marks and the root parsing — without
network, without git and without real checks: `subprocess` and `deploy_precheck` are substituted,
the repository is a dummy path in `tmp_path`.

Checked is what the gate stumbled on: the mark's position in the command (an echo with
`git push` inside an argument — not a deploy) and the repository actually checked
(`cd`/`-C` from the command itself, not the session directory).
"""
import re
import subprocess
import sys

import pytest

from claude_hook.gate import claude_hook_gate_deploy as gate
from claude_hook.gate.claude_hook_gate_deploy import (CLAUDE_HOOK_GATE_DEPLOY_MARKS,
                                                  claude_hook_gate_deploy_verdict,
                                                  claude_hook_gate_deploy_format,
                                                  claude_hook_gate_deploy_marks)

PASS = 'CLAUDE_GATE_DEPLOY_PASS'
def test_marks_recognize_deploy_forms():
    """Every regular deploy form is recognized: script, make, push, compose, ssh-prod."""
    for command in ('./deploy.sh', './deploy.sh --yes', 'make deploy', 'git push',
                    'git push origin master', 'git -C clacoto push', 'docker compose up -d',
                    'docker compose -f docker/ci.yml up -d', 'ssh user@prod docker compose up -d',
                    'ls && ./deploy.sh', 'git add -A; git push', 'FOO=1 git push'):
        assert claude_hook_gate_deploy_marks(command), command


def test_marks_stay_quiet_on_everything_else():
    """Not a deploy — empty: the gate stands on every `Bash` and has no right to make noise on `ls`."""
    for command in ('ls', 'git status', 'git commit -m push', 'git pushy', 'digit push',
                    'docker compose up', 'npm run build', 'cat deploy.sh', 'make coffee'):
        assert claude_hook_gate_deploy_marks(command) == '', command


def test_mark_inside_argument_is_not_deploy():
    """⚠ The historical self-blocking: an `echo` with `git push` inside an argument — not a deploy."""
    assert claude_hook_gate_deploy_marks('echo "git push" | tee log') == ''
    assert claude_hook_gate_deploy_marks('python -m x --cmd "./deploy.sh"') == ''


def test_mark_after_separator_and_in_case_insensitive():
    """The mark searches for a command after separators and case-insensitively — as the shell does."""
    assert claude_hook_gate_deploy_marks('git push')
    assert claude_hook_gate_deploy_marks('git status\ngit push')
    assert claude_hook_gate_deploy_marks('a || git push')
    assert claude_hook_gate_deploy_marks('GIT PUSH')


def test_not_deploy_never_runs_prechecks(monkeypatch):
    """No mark — no checks at all: two seconds of precheck on every `ls` is not a gate but a brake."""
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    verdict = claude_hook_gate_deploy_verdict('pytest -q', root='.')

    assert verdict == {'deploy': False, 'stopped': 0, 'found': [], 'why': '', 'root': ''}


def test_valve_releases_without_prechecks(monkeypatch):
    """The valve of one command: the deploy is recognized, no checks, `why` names the variable."""
    monkeypatch.setenv(PASS, '1')
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    verdict = claude_hook_gate_deploy_verdict('git push', root='.')

    assert verdict['deploy'] is True and verdict['stopped'] == 0
    assert PASS in verdict['why']


def test_clean_deploy_passes(monkeypatch):
    """A deploy with no holding findings passes; `why` carries the mark and the checked root."""
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])

    verdict = claude_hook_gate_deploy_verdict('./deploy.sh', root='.')

    assert verdict['deploy'] is True and verdict['stopped'] == 0
    assert 'deploy mark' in verdict['why']


def test_stop_findings_counted_on_verdict(monkeypatch):
    """Holding findings are strictly the `stop` level; warnings do not inflate the count."""
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [
        {'check': 'cyrillic', 'level': 'stop', 'where': 'a.py:3', 'what': 'cyrillic name'},
        {'check': 'order', 'level': 'stop', 'where': 'b.py', 'what': 'public after private'},
        {'check': 'js', 'level': 'look', 'where': 'c.js', 'what': 'take a look'},
    ])

    verdict = claude_hook_gate_deploy_verdict('git push', root='.')

    assert verdict['stopped'] == 2


def test_root_is_repo_of_command_not_of_session(monkeypatch):
    """⚠ `cd` into a submodule before a push: that is what must be checked — git is called with this directory."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_gate_deploy_verdict('cd sub && git push', root='/session')

    assert verdict['root'] == '/real/sub'
    assert calls and calls[-1][1:3] == ['-C', '/session/sub']


def test_root_last_change_of_directory_wins(monkeypatch):
    """A chain of cd: the last change is taken — the command will run where the shell stopped."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/deep', calls))

    verdict = claude_hook_gate_deploy_verdict('cd a && cd deeper && git push', root='.')

    assert verdict['root'] == '/real/deep'
    assert calls[-1][1:3] == ['-C', 'a/deeper']


def test_root_explicit_dash_capital_c(monkeypatch):
    """An explicit `git -C <directory>` — the same parsing as `cd`."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/py', calls))

    verdict = claude_hook_gate_deploy_verdict('git -C clacoto push', root='.')

    assert verdict['root'] == '/real/py'
    assert calls[-1][1:3] == ['-C', 'clacoto']


def test_root_quotes_stripped(monkeypatch):
    """The path's quotes are parsed: the path goes to git without them."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_gate_deploy_verdict("cd 'sub' && git push", root='.')

    assert calls[-1][1:3] == ['-C', 'sub']


def test_root_falls_back_when_git_says_no(monkeypatch):
    """Outside a git tree (or git did not start) — the command's own directory is checked."""
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('', returncode=1))
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])

    verdict = claude_hook_gate_deploy_verdict('cd sub && ./deploy.sh', root='/session')

    assert verdict['root'] == '/session/sub'


def test_root_pushd_moves_working_directory(monkeypatch):
    """`pushd` is also a cd: the push will happen in the directory pushd named; a relative one — against the hook's directory."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/web', calls))

    verdict = claude_hook_gate_deploy_verdict(
        'pushd web && git add -A && git commit -m x && git push -q origin HEAD', root='/session')

    assert verdict['root'] == '/real/web'
    assert calls[-1][1:3] == ['-C', '/session/web']


def test_root_cd_semicolon_moves_working_directory(monkeypatch):
    """`cd <dir>;` is also a cd: the separator kind does not change the repository choice."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_gate_deploy_verdict('cd sub; git push', root='/session')

    assert verdict['root'] == '/real/sub'
    assert calls[-1][1:3] == ['-C', '/session/sub']


def test_root_cd_after_push_does_not_move_the_check(monkeypatch):
    """⚠ A cd after the push is no longer the push's directory: `git push && cd other` is checked in the session directory."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/session', calls))

    verdict = claude_hook_gate_deploy_verdict('git push && cd other', root='/session')

    assert verdict['root'] == '/real/session'
    assert calls[-1][1:3] == ['-C', '/session']


def test_root_without_cd_stays_at_session_directory(monkeypatch):
    """Neither cd nor `-C` — the session's repository: the former behavior is unchanged."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/session', calls))

    verdict = claude_hook_gate_deploy_verdict(
        'git add -A && git commit -m x && git push -q origin HEAD', root='/session')

    assert verdict['root'] == '/real/session'
    assert calls[-1][1:3] == ['-C', '/session']


def test_format_empty_when_nothing_stops():
    """Nothing holds — nothing said: an empty string both on a clean deploy and on a non-deploy."""
    assert claude_hook_gate_deploy_format({'deploy': False, 'stopped': 0, 'found': [],
                                      'why': '', 'root': ''}) == ''
    assert claude_hook_gate_deploy_format({'deploy': True, 'stopped': 0, 'found': [],
                                      'why': 'clean', 'root': 'r'}) == ''


def test_format_names_count_valve_and_why(monkeypatch):
    """Held — the note names the stop-finding count, the reason, and the valve by name."""
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [
        {'check': 'cyrillic', 'level': 'stop', 'where': 'a.py:3', 'what': 'cyrillic name'}])

    verdict = claude_hook_gate_deploy_verdict('git push', root='.')
    text = claude_hook_gate_deploy_format(verdict)

    assert 'stop findings — 1' in text and PASS in text
    assert 'cyrillic name' in text


def test_each_mark_is_a_compiling_pattern():
    """The mark list is short and checkable: every mark compiles on its own; no-assert."""
    for one in CLAUDE_HOOK_GATE_DEPLOY_MARKS:
        re.compile(one)


def test_the_event_answers_on_a_harmless_command():
    """The hook shape: an ordinary command — a silent answer, git is not jerked."""
    assert gate.claude_hook_gate_deploy(
        {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'cwd': '.'}) == {}
    assert gate.claude_hook_gate_deploy({}) == {}
    assert gate.claude_hook_gate_deploy(None) == {}


def test_the_card_says_what_the_wiring_says():
    """The card must agree with hooks.json and the valve the gate reads."""
    assert gate.HOOK['event'] == 'PreToolUse'
    assert gate.HOOK['matcher'] == 'Bash'
    assert gate.HOOK['kind'] == 'gate'
    assert gate.HOOK['valve'] == gate.CLAUDE_HOOK_GATE_DEPLOY_PASS


# --- Private: below all the public ones (code_rules.md, §3) -----------------------

def _boom(*args, **kwargs):
    raise AssertionError('checks called where the gate must stay silent')


def _git_root(stdout, calls=None, returncode=0):
    """A substitution of `subprocess.run(['git','-C',here,'rev-parse',…])`: the root in `stdout`, the calls — in `calls`."""
    def fake(cmd, **kwargs):
        if calls is not None:
            calls.append(list(cmd))

        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr='')

    return fake



@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """No valve in the environment; instead of live git — a substitution that rides into the command's directory."""
    monkeypatch.delenv(PASS, raising=False)
    monkeypatch.setattr(gate.subprocess, 'run', _git_root(''))
