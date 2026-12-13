"""
Tests of the deploy checkpoint (`claude_hook_gate_deploy`): the deploy marks and the root parsing — without
a network, without git, and without real checks: `subprocess` and `deploy_precheck` are replaced,
the repository — a fictitious path in `tmp_path`.

Checked is what the checkpoint stumbled on: the position of the mark in the command (an echo with
`git push` inside the argument — is not a deploy) and the repository that is really checked
(`cd`/`-C` from the command itself, not the session directory).
"""
import subprocess
import sys

import pytest

from claude_hook.gate import claude_hook_gate_deploy as gate
from claude_hook.gate.claude_hook_gate_deploy import (CLAUDE_HOOK_GATE_DEPLOY_MARKS,
                                                  claude_hook_gate_deploy,
                                                  claude_hook_gate_deploy_format,
                                                  claude_hook_gate_deploy_marks)
from deploy_.deploy_precheck import DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_STOP

PASS = 'CLAUDE_GATE_DEPLOY_PASS'


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """No valve from the environment; instead of live git — a replacement that moves into the command directory."""
    monkeypatch.delenv(PASS, raising=False)
    monkeypatch.setattr(gate.subprocess, 'run', _git_root(''))


def test_marks_recognize_deploy_forms():
    """Each standard deploy form is recognized: script, make, push, compose, ssh-prod."""
    for command in ('./deploy.sh', './deploy.sh --yes', 'make deploy', 'git push',
                    'git push origin master', 'git -C clacoto push', 'docker compose up -d',
                    'docker compose -f docker/ci.yml up -d', 'ssh user@prod docker compose up -d',
                    'ls && ./deploy.sh', 'git add -A; git push', 'FOO=1 git push'):
        assert claude_hook_gate_deploy_marks(command), command


def test_marks_stay_quiet_on_everything_else():
    """Not a deploy — empty: the checkpoint stands on every `Bash` and has no right to make noise on `ls`."""
    for command in ('ls', 'git status', 'git commit -m push', 'git pushy', 'digit push',
                    'docker compose up', 'npm run build', 'cat deploy.sh', 'make coffee'):
        assert claude_hook_gate_deploy_marks(command) == '', command


def test_mark_inside_argument_is_not_deploy():
    """⚠ The historical self-block: an `echo` with `git push` inside the argument — is not a deploy."""
    assert claude_hook_gate_deploy_marks('echo "git push" | tee log') == ''
    assert claude_hook_gate_deploy_marks('python -m x --cmd "./deploy.sh"') == ''


def test_mark_after_separator_and_in_case_insensitive():
    """The mark looks for the command after separators and case-insensitively — like the shell."""
    assert claude_hook_gate_deploy_marks('git push')
    assert claude_hook_gate_deploy_marks('git status\ngit push')
    assert claude_hook_gate_deploy_marks('a || git push')
    assert claude_hook_gate_deploy_marks('GIT PUSH')


def test_not_deploy_never_runs_prechecks(monkeypatch):
    """No mark — no checks at all: two seconds of precheck on every `ls` is a brake, not a checkpoint."""
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    verdict = claude_hook_gate_deploy('pytest -q', root='.')

    assert verdict == {'deploy': False, 'stopped': 0, 'found': [], 'why': '', 'root': ''}


def test_valve_releases_without_prechecks(monkeypatch):
    """The valve of a single command: the deploy is recognized, no checks, the variable is named in `why`."""
    monkeypatch.setenv(PASS, '1')
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    verdict = claude_hook_gate_deploy('git push', root='.')

    assert verdict['deploy'] is True and verdict['stopped'] == 0
    assert PASS in verdict['why']


def test_clean_deploy_passes(monkeypatch):
    """A deploy without holding findings passes; `why` names the mark and the checked root."""
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])

    verdict = claude_hook_gate_deploy('./deploy.sh', root='.')

    assert verdict['deploy'] is True and verdict['stopped'] == 0
    assert 'deploy mark' in verdict['why']


def test_stop_findings_counted_on_verdict(monkeypatch):
    """Holders — strictly the "stop" level; warnings do not inflate the count."""
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [
        {'check': 'cyrillic', 'level': DEPLOY_PRECHECK_STOP, 'where': 'a.py:3', 'what': 'name in Cyrillic'},
        {'check': 'order', 'level': DEPLOY_PRECHECK_STOP, 'where': 'b.py', 'what': 'public after private'},
        {'check': 'js', 'level': DEPLOY_PRECHECK_LOOK, 'where': 'c.js', 'what': 'a look'},
    ])

    verdict = claude_hook_gate_deploy('git push', root='.')

    assert verdict['stopped'] == 2


def test_root_is_repo_of_command_not_of_session(monkeypatch):
    """⚠ `cd` into a submodule before push: it is the one to check — git is called with this directory."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_gate_deploy('cd sub && git push', root='/session')

    assert verdict['root'] == '/real/sub'
    assert calls and calls[-1][1:3] == ['-C', '/session/sub']


def test_root_last_change_of_directory_wins(monkeypatch):
    """A chain of cd: the last change is taken — the command runs where the shell stopped."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/deep', calls))

    verdict = claude_hook_gate_deploy('cd a && cd deeper && git push', root='.')

    assert verdict['root'] == '/real/deep'
    assert calls[-1][1:3] == ['-C', 'a/deeper']


def test_root_explicit_dash_capital_c(monkeypatch):
    """An explicit `git -C <directory>` — the same parsing as for `cd`."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/py', calls))

    verdict = claude_hook_gate_deploy('git -C clacoto push', root='.')

    assert verdict['root'] == '/real/py'
    assert calls[-1][1:3] == ['-C', 'clacoto']


def test_root_quotes_stripped(monkeypatch):
    """Path quotes are parsed: the path goes to git without them."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_gate_deploy("cd 'sub' && git push", root='.')

    assert calls[-1][1:3] == ['-C', 'sub']


def test_root_falls_back_when_git_says_no(monkeypatch):
    """Outside a git tree (or git did not start) — the directory of the command itself is checked."""
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('', returncode=1))
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])

    verdict = claude_hook_gate_deploy('cd sub && ./deploy.sh', root='/session')

    assert verdict['root'] == '/session/sub'


def test_root_pushd_moves_working_directory(monkeypatch):
    """`pushd` is also cd: the push happens in the directory pushd named; a relative one — against the hook directory."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/web', calls))

    verdict = claude_hook_gate_deploy(
        'pushd web && git add -A && git commit -m x && git push -q origin HEAD', root='/session')

    assert verdict['root'] == '/real/web'
    assert calls[-1][1:3] == ['-C', '/session/web']


def test_root_cd_semicolon_moves_working_directory(monkeypatch):
    """`cd <dir>;` is also cd: the separator kind does not change the repository choice."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_gate_deploy('cd sub; git push', root='/session')

    assert verdict['root'] == '/real/sub'
    assert calls[-1][1:3] == ['-C', '/session/sub']


def test_root_cd_after_push_does_not_move_the_check(monkeypatch):
    """⚠ cd after the push is no longer the push directory: `git push && cd other` is checked in the session directory."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/session', calls))

    verdict = claude_hook_gate_deploy('git push && cd other', root='/session')

    assert verdict['root'] == '/real/session'
    assert calls[-1][1:3] == ['-C', '/session']


def test_root_without_cd_stays_at_session_directory(monkeypatch):
    """Neither cd nor `-C` — the session repository: the former behavior is unchanged."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/session', calls))

    verdict = claude_hook_gate_deploy(
        'git add -A && git commit -m x && git push -q origin HEAD', root='/session')

    assert verdict['root'] == '/real/session'
    assert calls[-1][1:3] == ['-C', '/session']


def test_format_empty_when_nothing_stops():
    """Not holding — not speaking: an empty string for a clean deploy and for a non-deploy."""
    assert claude_hook_gate_deploy_format({'deploy': False, 'stopped': 0, 'found': [],
                                      'why': '', 'root': ''}) == ''
    assert claude_hook_gate_deploy_format({'deploy': True, 'stopped': 0, 'found': [],
                                      'why': 'clean', 'root': 'r'}) == ''


def test_format_names_count_valve_and_why(monkeypatch):
    """Holding — the remark names the number of stop findings, the reason, and the valve with a call by name."""
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [
        {'check': 'cyrillic', 'level': DEPLOY_PRECHECK_STOP, 'where': 'a.py:3', 'what': 'cyrillic name'}])

    verdict = claude_hook_gate_deploy('git push', root='.')
    text = claude_hook_gate_deploy_format(verdict)

    assert 'findings — 1' in text and PASS in text
    assert 'cyrillic name' in text


def test_main_marks_lists_the_patterns(monkeypatch, capsys):
    """`--marks` prints the list of marks — the checkpoint's self-check goes by it, not by copy-paste."""
    monkeypatch.setattr(sys, 'argv', ['claude_hook_gate_deploy.py', '--marks'])

    assert gate.main() == 0
    assert capsys.readouterr().out.splitlines() == list(CLAUDE_HOOK_GATE_DEPLOY_MARKS)


def test_look_passes_harmless_command():
    """The view for the wrapping: an ordinary command — an empty remark, git is not touched."""
    assert gate._look({'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'cwd': '.'}) == ''


# --- Private: below all publics (code_rules.md, §3) --------------------------

def _boom(*args, **kwargs):
    raise AssertionError('checks were called where the checkpoint must stay silent')


def _git_root(stdout, calls=None, returncode=0):
    """Replacement for `subprocess.run(['git','-C',here,'rev-parse',…])`: the root is `stdout`, the calls go into `calls`."""
    def fake(cmd, **kwargs):
        if calls is not None:
            calls.append(list(cmd))

        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr='')

    return fake
