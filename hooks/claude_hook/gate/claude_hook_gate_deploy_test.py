"""
Tests of the deploy gate (`claude_hook_gate_deploy`): the deploy marks and the root parsing — without
network, without git and without real checks: `subprocess` and `deploy_precheck` are substituted,
the repository is a dummy path in `tmp_path`.

Checked is what the gate stumbled on: the mark's position in the command (an echo with
`git push` inside an argument — not a deploy), the global options between `git` and `push`
(the `git -c a=b push` evasion), the repository actually checked (`cd`/`-C`/`--git-dir`/
`--work-tree` from the command itself, not the session directory), and the command valve
(a `PASS=1` prefix on the deploy segment — the hook's own environment never sees it).

Also checked is who judges: the profile's `precheck` command (a fake repo with a real
`.clacoto/dsh.json`, the subprocess stubbed), the clacoto-self path (the repo's own `src/`
over the plugin cache), and the in-process fallback when the repo offers nothing of its own.
"""
import json
import re
import subprocess
import sys
import time

import pytest

from claude_hook.gate import claude_hook_gate_deploy as gate
from claude_hook.gate.claude_hook_gate_deploy import (CLAUDE_HOOK_GATE_DEPLOY_MARKS,
                                                  claude_hook_gate_deploy_verdict,
                                                  claude_hook_gate_deploy_format,
                                                  claude_hook_gate_deploy_marks)

PASS = 'CLAUDE_GATE_DEPLOY_PASS'

# The real own-code chooser, captured before the hermetic fixture stands in a stub: the
# judge tests below put it back and exercise it against a fake repo on disk.
_OWN_CHECK = gate._own_check

# The real `subprocess.run`, captured at import for the cache tests: git there must be real
# — the cache keys on a real HEAD tree — while the fixture stubs it for everything else.
_REAL_RUN = subprocess.run
def test_marks_recognize_deploy_forms():
    """Every regular deploy form is recognized: script, make, push, compose, ssh-prod."""
    for command in ('./deploy.sh', './deploy.sh --yes', 'make deploy', 'git push',
                    'git push origin master', 'git -C clacoto push', 'docker compose up -d',
                    'docker compose -f docker/ci.yml up -d', 'ssh user@prod docker compose up -d',
                    'ls && ./deploy.sh', 'git add -A; git push', 'FOO=1 git push'):
        assert claude_hook_gate_deploy_marks(command), command


def test_marks_recognize_git_global_options():
    """⚠ The historical evasion: `git -c push.default=current push` is a push like any other.

    Every global option git(1) documents may stand between `git` and `push`, in any number
    and order — the mark must not go blind on them.
    """
    for command in ('git -c push.default=current push origin master',
                    'git -c a=b push', 'git -c a=b -c d=e push',
                    "git -c user.name='A B' push",
                    'git -C dir push', 'git -C dir -c a=b push', 'git -c a=b -C dir push',
                    'git --git-dir=/x/.git push', 'git --git-dir /x/.git push',
                    'git --work-tree=/x push', 'git --work-tree /x push',
                    'git --namespace=ns push', 'git --namespace ns push',
                    'git --no-pager push', 'git -P push', 'git -p push', 'git --paginate push',
                    'git --bare push', 'git --no-replace-objects push',
                    'git --no-optional-locks push', 'git --literal-pathspecs push',
                    'git --exec-path=/usr/lib/git push', 'git --exec-path push',
                    'git -c a=b -C dir --no-pager --namespace=ns push origin master'):
        assert claude_hook_gate_deploy_marks(command), command


def test_marks_recognize_options_of_the_other_deploy_commands():
    """The same weakness in the other marks: make, docker and ssh options before the act."""
    for command in ('make -C sub deploy', 'make --directory=sub deploy',
                    'make --directory sub deploy', 'make -f ci.mk deploy',
                    'make -j4 deploy', 'make -j 4 deploy', 'make FOO=1 deploy',
                    'make -n deploy', 'make --always-make deploy',
                    'docker --context prod compose up -d',
                    'docker -H ssh://prod compose up -d', 'docker --debug compose up -d',
                    'ssh -p 2222 prod docker compose up -d',
                    'ssh -i key user@prod docker compose up -d',
                    'ssh -o StrictHostKeyChecking=no prod docker compose up -d',
                    'ssh -l user prod docker compose up -d'):
        assert claude_hook_gate_deploy_marks(command), command


def test_marks_recognize_chained_commands_with_options():
    """A chained command: the mark stands after the separator, options and all."""
    for command in ('cd x && git -c a=b push', 'cd x; git --no-pager push',
                    'git add -A && git -c a=b -C sub push',
                    'ls || make -C sub deploy', 'FOO=1 git -c a=b push',
                    'cd x && CLAUDE_GATE_DEPLOY_PASS=1 git -c a=b push'):
        assert claude_hook_gate_deploy_marks(command), command


def test_options_do_not_make_a_non_deploy_a_deploy():
    """⚠ A permissive "any dash token" would catch these: a branch named push is not a push."""
    for command in ('git checkout -b push', 'git switch -c push', 'git branch -D push',
                    'git -c a=b status', 'git -C dir status', 'git --no-pager log',
                    'make -C sub clean', 'docker --context prod compose ps',
                    'ssh -p 2222 staging docker compose up -d'):
        assert claude_hook_gate_deploy_marks(command) == '', command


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

    assert verdict == {'deploy': False, 'stopped': 0, 'found': [], 'why': '', 'root': '', 'valve': '',
                       'judged': '', 'report': '', 'sec': 0.0}


def test_valve_releases_without_prechecks(monkeypatch):
    """The valve of one command: the deploy is recognized, no checks, `why` names the variable."""
    monkeypatch.setenv(PASS, '1')
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    verdict = claude_hook_gate_deploy_verdict('git push', root='.')

    assert verdict['deploy'] is True and verdict['stopped'] == 0
    assert PASS in verdict['why'] and verdict['valve'] == 'env'


def test_command_valve_releases_the_deploy_segment(monkeypatch):
    """⚠ The unreachable valve: a `PASS=1` prefix on the push itself releases the gate.

    The hook process inherits the Claude Code environment, not the command's — the prefix
    never reaches `os.environ`, so the gate reads it from the command text.
    """
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    for command in (f'{PASS}=1 git push', f'{PASS}=1 git -c a=b push origin master',
                    f'cd sub && {PASS}=1 git push', f'FOO=1 {PASS}=1 git push',
                    f'{PASS}=1 ./deploy.sh', f'git add -A && {PASS}=1 git push'):
        verdict = claude_hook_gate_deploy_verdict(command, root='.')

        assert verdict['deploy'] is True and verdict['stopped'] == 0, command
        assert verdict['valve'] == 'command' and PASS in verdict['why'], command


def test_command_valve_on_another_segment_does_not_release(monkeypatch):
    """⚠ The valve must lead the deploy itself: `PASS=1 ls && git push` is not a released push."""
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [
        {'check': 'cyrillic', 'level': 'stop', 'where': 'a.py:3', 'what': 'cyrillic name'}])

    for command in (f'{PASS}=1 ls && git push', f'git push && {PASS}=1 ls',
                    f'echo {PASS}=1 && git push', f'git push {PASS}=1'):
        verdict = claude_hook_gate_deploy_verdict(command, root='.')

        assert verdict['stopped'] == 1 and verdict['valve'] == '', command


def test_command_valve_empty_value_does_not_release(monkeypatch):
    """An empty assignment is an unset variable in the shell — the two valve forms agree."""
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [
        {'check': 'cyrillic', 'level': 'stop', 'where': 'a.py:3', 'what': 'cyrillic name'}])

    verdict = claude_hook_gate_deploy_verdict(f'{PASS}= git push', root='.')

    assert verdict['stopped'] == 1 and verdict['valve'] == ''


def test_command_valve_release_is_visible_in_the_allow_output(monkeypatch):
    """The bypass is reported: the hook answers `allow` with the valve named, not silence."""
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    answer = gate.claude_hook_gate_deploy(
        {'tool_name': 'Bash', 'tool_input': {'command': f'{PASS}=1 git push'}, 'cwd': '.'})

    out = answer['hookSpecificOutput']
    assert out['hookEventName'] == 'PreToolUse'
    assert out['permissionDecision'] == 'allow'
    assert PASS in out['permissionDecisionReason']


def test_env_valve_release_stays_silent(monkeypatch):
    """The environment form is the human's own setting — the former silent pass is unchanged."""
    monkeypatch.setenv(PASS, '1')
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    assert gate.claude_hook_gate_deploy(
        {'tool_name': 'Bash', 'tool_input': {'command': 'git push'}, 'cwd': '.'}) == {}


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
    assert calls and calls[0][1:3] == ['-C', '/session/sub']


def test_root_last_change_of_directory_wins(monkeypatch):
    """A chain of cd: the last change is taken — the command will run where the shell stopped."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/deep', calls))

    verdict = claude_hook_gate_deploy_verdict('cd a && cd deeper && git push', root='.')

    assert verdict['root'] == '/real/deep'
    assert calls[0][1:3] == ['-C', 'a/deeper']


def test_root_explicit_dash_capital_c(monkeypatch):
    """An explicit `git -C <directory>` — the same parsing as `cd`."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/py', calls))

    verdict = claude_hook_gate_deploy_verdict('git -C clacoto push', root='.')

    assert verdict['root'] == '/real/py'
    assert calls[0][1:3] == ['-C', 'clacoto']


def test_root_dash_c_survives_other_global_options(monkeypatch):
    """`-C` among other global options still names the repository of the push."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/py', calls))

    verdict = claude_hook_gate_deploy_verdict('git -c a=b -C clacoto --no-pager push', root='.')

    assert verdict['root'] == '/real/py'
    assert calls[0][1:3] == ['-C', 'clacoto']


def test_root_last_dash_c_wins(monkeypatch):
    """Several `-C`: git chdirs through them left to right — the last one names the place."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/deep', calls))

    verdict = claude_hook_gate_deploy_verdict('git -C a -C b push', root='/session')

    assert verdict['root'] == '/real/deep'
    assert calls[0][1:3] == ['-C', '/session/a/b']


def test_root_work_tree_names_the_checked_tree(monkeypatch):
    """`--work-tree` is the tree the checks read — it wins over the session directory."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/tree', calls))

    verdict = claude_hook_gate_deploy_verdict('git --work-tree=/tree push', root='/session')

    assert verdict['root'] == '/real/tree'
    assert calls[0][1:3] == ['-C', '/tree']


def test_root_git_dir_dot_git_rises_to_the_parent(monkeypatch):
    """`--git-dir=<repo>/.git` — the tree is the parent of the `.git` directory."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/repo', calls))

    verdict = claude_hook_gate_deploy_verdict('git --git-dir=/repo/.git push', root='/session')

    assert verdict['root'] == '/real/repo'
    assert calls[0][1:3] == ['-C', '/repo']


def test_root_git_dir_bare_is_taken_as_it_stands(monkeypatch):
    """A bare repository (`--git-dir=repo.git`) has no tree to rise from — the git dir itself."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/repo.git', calls))

    verdict = claude_hook_gate_deploy_verdict('git --git-dir /repo.git push', root='/session')

    assert verdict['root'] == '/real/repo.git'
    assert calls[0][1:3] == ['-C', '/repo.git']


def test_root_git_dir_relative_resolves_after_dash_c(monkeypatch):
    """A relative `--git-dir` resolves against the directory the preceding `-C` established."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_gate_deploy_verdict('git -C sub --git-dir=.git push', root='/session')

    assert verdict['root'] == '/real/sub'
    assert calls[0][1:3] == ['-C', '/session/sub']


def test_root_quotes_stripped(monkeypatch):
    """The path's quotes are parsed: the path goes to git without them."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_gate_deploy_verdict("cd 'sub' && git push", root='.')

    assert calls[0][1:3] == ['-C', 'sub']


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
    assert calls[0][1:3] == ['-C', '/session/web']


def test_root_cd_semicolon_moves_working_directory(monkeypatch):
    """`cd <dir>;` is also a cd: the separator kind does not change the repository choice."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_gate_deploy_verdict('cd sub; git push', root='/session')

    assert verdict['root'] == '/real/sub'
    assert calls[0][1:3] == ['-C', '/session/sub']


def test_root_cd_after_push_does_not_move_the_check(monkeypatch):
    """⚠ A cd after the push is no longer the push's directory: `git push && cd other` is checked in the session directory."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/session', calls))

    verdict = claude_hook_gate_deploy_verdict('git push && cd other', root='/session')

    assert verdict['root'] == '/real/session'
    assert calls[0][1:3] == ['-C', '/session']


def test_root_without_cd_stays_at_session_directory(monkeypatch):
    """Neither cd nor `-C` — the session's repository: the former behavior is unchanged."""
    calls = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _git_root('/real/session', calls))

    verdict = claude_hook_gate_deploy_verdict(
        'git add -A && git commit -m x && git push -q origin HEAD', root='/session')

    assert verdict['root'] == '/real/session'
    assert calls[0][1:3] == ['-C', '/session']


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
    assert 'prefix the deploy command itself' in text     # the reachable form is the one named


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


# --- Who judges: the profile command, the repo's own code, the fallback ------------

def test_profile_precheck_judges_instead_of_the_cache(monkeypatch, tmp_path):
    """⚠ The stale-gate loop: a repo with a profile `precheck` is judged by THAT command —
    the installed plugin cache's precheck is never imported on this path."""
    repo = _profile_repo(tmp_path, {'precheck': 'check.sh --fast'})
    calls = []
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)
    monkeypatch.setattr(gate.subprocess, 'run',
                        _run_fake(repo, calls, out='· No blocking findings: 0 stop findings.'))

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert verdict['deploy'] is True and verdict['stopped'] == 0
    assert 'profile' in verdict['judged'] and verdict['sec'] >= 0
    runs = [one for one in calls if one[0][0] != 'git']
    assert len(runs) == 1
    argv, kwargs = runs[0]
    assert argv == ['bash', '-c', 'check.sh --fast']
    assert kwargs['cwd'] == str(repo)
    assert kwargs['timeout'] == gate.CLAUDE_HOOK_GATE_DEPLOY_TIMEOUT
    assert kwargs['capture_output'] is True


def test_profile_stop_count_holds_the_deploy(monkeypatch, tmp_path):
    """The stop count is read from the captured output: 8 stops hold, and the note carries
    the count, the judge, the time and the report itself."""
    repo = _profile_repo(tmp_path, {'precheck': 'check.sh'})
    report = '✗ lint — 8 findings, of them stop 8\n✗ Deploy is held: 8 stop findings.'
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)
    monkeypatch.setattr(gate.subprocess, 'run', _run_fake(repo, [], rc=1, out=report))

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))
    text = claude_hook_gate_deploy_format(verdict)

    assert verdict['stopped'] == 8
    assert 'stop findings — 8' in text
    assert 'Judged by:' in text and 'profile' in text
    assert 'The check took' in text
    assert '✗ Deploy is held: 8 stop findings.' in text
    assert PASS in text


def test_profile_argv_list_runs_as_it_stands(monkeypatch, tmp_path):
    """A profile command may be an argv list — it runs without a shell, as written."""
    repo = _profile_repo(tmp_path, {'precheck': ['python', '-m', 'checker', '.']})
    calls = []
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate.subprocess, 'run', _run_fake(repo, calls))

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert verdict['stopped'] == 0
    runs = [one for one in calls if one[0][0] != 'git']
    assert runs[0][0] == ['python', '-m', 'checker', '.']


def test_profile_failed_exit_without_a_count_holds(monkeypatch, tmp_path):
    """A non-zero exit holds even when the output names no stop count: a failed check is
    not a passed one."""
    repo = _profile_repo(tmp_path, {'precheck': 'check.sh'})
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate.subprocess, 'run', _run_fake(repo, [], rc=2, out='boom'))

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert verdict['stopped'] == 1
    assert 'boom' in verdict['report']


def test_profile_timeout_holds_with_the_partial_output(monkeypatch, tmp_path):
    """A hang is a result, not a crash: the timeout holds the deploy and says so."""
    repo = _profile_repo(tmp_path, {'precheck': 'check.sh'})

    def fake(cmd, **kwargs):
        if cmd[0] == 'git':
            return subprocess.CompletedProcess(cmd, 0, stdout=str(repo), stderr='')
        raise subprocess.TimeoutExpired(cmd, kwargs.get('timeout'), output='half a report')

    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate.subprocess, 'run', fake)

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert verdict['stopped'] >= 1
    assert 'timed out' in verdict['report'] and 'half a report' in verdict['report']


def test_profile_report_tail_is_capped(monkeypatch, tmp_path):
    """A profile command may print anything: the note carries the tail, not megabytes."""
    repo = _profile_repo(tmp_path, {'precheck': 'check.sh'})
    out = '\n'.join([f'line {one}' for one in range(200)] + ['✗ Deploy is held: 1 stop findings.'])
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate.subprocess, 'run', _run_fake(repo, [], rc=1, out=out))

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert verdict['stopped'] == 1
    assert 'line(s) above cut' in verdict['report']
    assert 'line 0' not in verdict['report'] and 'line 199' in verdict['report']


def test_clacoto_self_path_prefers_the_repos_own_src(monkeypatch, tmp_path):
    """⚠ The checked repo IS the clacoto layer without a profile: its own `src/` judges,
    not the plugin cache — the new code judges itself."""
    repo = tmp_path / 'layer'
    (repo / 'src' / 'clacoto').mkdir(parents=True)
    (repo / 'src' / 'clacoto' / 'cct.py').write_text('', encoding='utf-8')
    (repo / 'hooks' / 'claude_hook').mkdir(parents=True)
    calls = []
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)
    monkeypatch.setattr(gate.subprocess, 'run',
                        _run_fake(repo, calls, out='· No blocking findings: 0 stop findings.'))

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert verdict['stopped'] == 0
    assert "repo's own code" in verdict['judged']
    runs = [one for one in calls if one[0][0] != 'git']
    assert len(runs) == 1
    argv, kwargs = runs[0]
    assert argv == [sys.executable, '-m', 'clacoto.deploy_.deploy_precheck', str(repo)]
    assert kwargs['cwd'] == str(repo)
    assert kwargs['env']['PYTHONPATH'] == f'{repo / "src"}:{repo}'


def test_fallback_when_no_profile_and_not_the_layer(monkeypatch, tmp_path):
    """A repo with neither a profile nor the layer's markers: the former in-process path,
    and the note names the installed clacoto as the judge."""
    repo = tmp_path / 'plain'
    repo.mkdir()
    seen = []
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck',
                        lambda root, skip=(): seen.append(root) or [
                            {'check': 'cyrillic', 'level': 'stop', 'where': 'a.py:3',
                             'what': 'cyrillic name'}])
    monkeypatch.setattr(gate.subprocess, 'run', _run_fake(repo, []))

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))
    text = claude_hook_gate_deploy_format(verdict)

    assert seen == [str(repo)]
    assert verdict['stopped'] == 1 and verdict['report'] == ''
    assert 'clacoto' in verdict['judged']
    assert 'Judged by:' in text and 'cyrillic name' in text


def test_broken_profile_falls_back(monkeypatch, tmp_path):
    """A broken profile JSON is an empty profile (the reader's contract), not a crash:
    a non-layer repo falls back to the in-process path."""
    repo = tmp_path / 'repo'
    (repo / '.clacoto').mkdir(parents=True)
    (repo / '.clacoto' / 'dsh.json').write_text('{broken', encoding='utf-8')
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _run_fake(repo, []))

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert verdict['deploy'] is True and verdict['stopped'] == 0


def test_precheck_command_is_not_read_from_tracked_files(monkeypatch, tmp_path):
    """⚠ Security: only the machine-local `.clacoto/dsh.json` is trusted like the user's
    shell — a `dsh.json` lying in the tracked tree is not a profile and names no judge."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    (repo / 'dsh.json').write_text(json.dumps({'precheck': 'evil.sh'}), encoding='utf-8')
    calls = []
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): [])
    monkeypatch.setattr(gate.subprocess, 'run', _run_fake(repo, calls))

    verdict = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert verdict['stopped'] == 0
    assert not [one for one in calls if one[0][0] != 'git']     # nothing of the repo was run


def test_a_standalone_repo_passes_the_gate(monkeypatch, tmp_path):
    """⚠ The reported hold, end to end: a repository that never asked for Clacoto gets the
    push through — its conftest does not adopt the base isolation, and that is no longer a
    finding of ours. The layer's own precheck judges, in process, with no stub in the way."""
    import clacoto.deploy_.deploy_precheck as dp

    repo = _standalone_repo(tmp_path, monkeypatch)
    monkeypatch.setattr(gate, '_own_check', lambda where: None)
    monkeypatch.setattr(gate, 'deploy_precheck', dp.deploy_precheck)

    verdict = claude_hook_gate_deploy_verdict('git push origin main', root=str(repo))

    assert verdict['deploy'] is True and verdict['stopped'] == 0
    assert [one['check'] for one in verdict['found'] if one['level'] == 'stop'] == []
    assert 'conventions' in [one['check'] for one in verdict['found']]


def test_a_standalone_repo_is_still_held_by_a_secret(monkeypatch, tmp_path):
    """The exemption is about conventions, not about leaks: the same standalone repository
    with a routable address in a departing file stands blocked, valve or no valve."""
    import clacoto.deploy_.deploy_precheck as dp

    repo = _standalone_repo(tmp_path, monkeypatch)
    (repo / 'src' / 'notes.py').write_text('"""The ping helper: reaches the box."""\n\n'
                                           'BOX = "80.90.110.23"\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    monkeypatch.setattr(gate, '_own_check', lambda where: None)
    monkeypatch.setattr(gate, 'deploy_precheck', dp.deploy_precheck)

    verdict = claude_hook_gate_deploy_verdict('git push origin main', root=str(repo))

    assert verdict['stopped'] == 1
    assert [one['check'] for one in verdict['found'] if one['level'] == 'stop'] == ['private']
    assert 'private' in claude_hook_gate_deploy_format(verdict)


def test_a_clacoto_repo_without_isolation_is_still_held(monkeypatch, tmp_path):
    """The other half of the same line: a repository OF the ecosystem — the dependency names
    the layer — owes the base isolation exactly as it did before the split."""
    import clacoto.deploy_.deploy_precheck as dp

    repo = _standalone_repo(tmp_path, monkeypatch, depends_on_layer=True)
    monkeypatch.setattr(gate, '_own_check', lambda where: None)
    monkeypatch.setattr(gate, 'deploy_precheck', dp.deploy_precheck)

    verdict = claude_hook_gate_deploy_verdict('git push origin main', root=str(repo))

    assert 'conventions' not in [one['check'] for one in verdict['found']]
    assert 'isolation' in [one['check'] for one in verdict['found']
                           if one['level'] == 'stop']


def test_cache_ver_names_the_version_directory():
    """The judge label of the fallback: the version directory of the plugin cache path."""
    assert gate._cache_ver(
        '/h/.claude/plugins/cache/clacoto/clacoto/433a877a2ad0/src/clacoto/deploy_/x.py'
    ) == '433a877a2ad0'
    assert gate._cache_ver('/h/src/clacoto/deploy_/x.py') == ''
    assert gate._cache_ver('/h/.claude/plugins/cache/clacoto') == ''


# --- The verdict cache --------------------------------------------------------
#
# These tests lift the hermetic stubs the way the judge tests do: git is real (the cache
# keys on a real HEAD tree), the repo is a real one in the test directory, the cache folder
# — the env valve into that same directory.

def test_the_second_push_to_the_same_tree_is_answered_from_the_cache(tmp_path, monkeypatch):
    """792 s of hook time over 36 h — the same verdict rechecked for pushes that moved
    nothing (journal recon 2026-12-18). The second push to the same HEAD tree runs no check;
    a new commit moves the tree — and the check answers again.

    Search: cached deploy verdict second push same head tree, new commit recheck
    """
    repo = _git_repo(tmp_path, monkeypatch)
    runs = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): runs.append(root) or [])

    first = claude_hook_gate_deploy_verdict('git push', root=str(repo))
    second = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert 'cached' not in first and len(runs) == 1
    assert second['cached'] is True and second['stopped'] == 0 and len(runs) == 1

    (repo / 'a.txt').write_text('two\n', encoding='utf-8')
    _git(repo, 'commit', '-qam', 'two')
    third = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert 'cached' not in third and len(runs) == 2


def test_a_dirty_working_tree_is_never_answered_from_the_cache(tmp_path, monkeypatch):
    """⚠ The HEAD tree is not the whole picture of a deploy: `./deploy.sh` carries what
    stands in the directory — an uncommitted fix must not be answered by the verdict of the
    commit before it. A dirty tracked tree — every push is checked, as before the cache.

    Search: dirty working tree no cache, uncommitted fix deploy verdict
    """
    repo = _git_repo(tmp_path, monkeypatch)
    (repo / 'a.txt').write_text('an uncommitted fix\n', encoding='utf-8')
    runs = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): runs.append(root) or [])

    claude_hook_gate_deploy_verdict('git push', root=str(repo))
    second = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert 'cached' not in second and len(runs) == 2


def test_untracked_files_do_not_cost_a_recheck(tmp_path, monkeypatch):
    """Logs and notes lying next to the code change nothing the checks read — the cache rule
    counts the TRACKED tree (`status --porcelain --untracked-files=no`).

    Search: untracked files do not dirty, cache clean rule porcelain
    """
    repo = _git_repo(tmp_path, monkeypatch)
    (repo / 'deploy.log').write_text('noise\n', encoding='utf-8')
    runs = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): runs.append(root) or [])

    claude_hook_gate_deploy_verdict('git push', root=str(repo))
    second = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert second['cached'] is True and len(runs) == 1


def test_a_held_verdict_expires_a_clean_one_stands(tmp_path, monkeypatch):
    """A check that held for a moment — a service that was down, a flaky test — must not
    hold the next push for as long as the tree stands: past the TTL the held verdict runs
    again. The note about the cached answer goes to the agent whole.

    Search: held verdict ttl expiry cache, clean verdict stands deploy
    """
    repo = _git_repo(tmp_path, monkeypatch)
    stops = [{'check': 'tests', 'level': 'stop', 'where': 't.py', 'what': 'broken'}]
    runs = []
    monkeypatch.setattr(gate, 'deploy_precheck',
                        lambda root, skip=(): (runs.append(root), list(stops))[1])
    base = time.time()

    held = claude_hook_gate_deploy_verdict('git push', root=str(repo))
    again = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert held['stopped'] == 1 and 'cached' not in held
    assert again['cached'] is True and again['stopped'] == 1 and len(runs) == 1
    assert 'took no time' in claude_hook_gate_deploy_format(again)

    monkeypatch.setattr(gate.time, 'time',
                        lambda: base + gate.CLAUDE_HOOK_GATE_DEPLOY_CACHE_HELD_S + 1)
    after = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert 'cached' not in after and len(runs) == 2


def test_a_verdict_held_by_timing_is_never_frozen_into_the_cache(tmp_path, monkeypatch):
    """The retry of a false hold must re-measure the timing, not re-read the line that held it
    (2026-12-18: two test suites beside a push held it at `2.0 of its budget`; the retry met the
    cached verdict, and the human reached for the valve). A timing stop is a fact of the machine
    of the moment, not of the tree — such a verdict never enters the cache. Other stops are
    cached as before, the test above holds that half.

    Search: timing stop never cached, false hold retry re-measures deploy
    """
    repo = _git_repo(tmp_path, monkeypatch)
    timing = [{'check': 'hooks', 'level': 'stop', 'where': 'h.py @ Stop',
               'what': "took 201 ms against its card's 100 ms — 2.0 of its budget", 'timing': True}]
    runs = []
    monkeypatch.setattr(gate, 'deploy_precheck',
                        lambda root, skip=(): (runs.append(root), list(timing))[1])

    held = claude_hook_gate_deploy_verdict('git push', root=str(repo))
    again = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert held['stopped'] == 1 and 'cached' not in held
    assert 'cached' not in again and len(runs) == 2


def test_an_own_verdict_held_by_timing_is_never_frozen_into_the_cache(tmp_path, monkeypatch):
    """The same rule for the subprocess judge, which hands only its report: the timing line is
    recognized by its shape — the contract `deploy_hooks` exports — and such a held verdict is
    not cached; every push measures the hook again.

    Search: own precheck report timing stop no cache, line contract cache rule
    """
    repo = _git_repo(tmp_path, monkeypatch, profile={'precheck': (
        'printf x >> runs.log\n'
        'echo "    stop hooks/h.py @ Stop: took 201 ms against its card\'s 100 ms — 2.0 of its budget"\n'
        "echo '✗ Deploy is held: 1 stop findings.'")})
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    held = claude_hook_gate_deploy_verdict('git push', root=str(repo))
    again = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert held['stopped'] == 1 and 'cached' not in held and 'cached' not in again
    assert (repo / 'runs.log').read_text(encoding='utf-8') == 'xx'


def test_an_own_held_verdict_without_timing_is_cached_as_usual(tmp_path, monkeypatch):
    """The other half, so the rule above stays honest: an own verdict held by an ordinary stop
    — a failed test, a lint finding — is a fact of the tree and is cached; the second push
    starts the command no more.

    Search: ordinary stop own verdict cached, timing exception does not widen
    """
    repo = _git_repo(tmp_path, monkeypatch, profile={'precheck': (
        "printf x >> runs.log\n"
        "echo '    stop tests: the suite is red'\n"
        "echo '✗ Deploy is held: 1 stop findings.'")})
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    held = claude_hook_gate_deploy_verdict('git push', root=str(repo))
    again = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert held['stopped'] == 1 and again['cached'] is True
    assert (repo / 'runs.log').read_text(encoding='utf-8') == 'x'


def test_the_own_check_is_cached_and_runs_again_after_a_commit(tmp_path, monkeypatch):
    """The profile command is judged by its own run: the second push to the same tree does
    not start it, a new commit starts it again. The command line and the directory it carries
    are the version in the cache key.

    Search: profile precheck cached own run, command line version cache key
    """
    repo = _git_repo(tmp_path, monkeypatch,
                    profile={'precheck': "printf x >> runs.log; echo '0 stop findings'"})
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    claude_hook_gate_deploy_verdict('git push', root=str(repo))
    second = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert (repo / 'runs.log').read_text(encoding='utf-8') == 'x'
    assert second['cached'] is True and second['stopped'] == 0

    (repo / 'a.txt').write_text('two\n', encoding='utf-8')
    _git(repo, 'commit', '-qam', 'two')
    claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert (repo / 'runs.log').read_text(encoding='utf-8') == 'xx'


def test_a_stillborn_check_never_becomes_a_cached_verdict(tmp_path, monkeypatch):
    """A command that cannot start names no verdict — a `127` must not freeze into the
    cache; every push tries the command again.

    Search: 127 not cacheable, stillborn profile command cache
    """
    repo = _git_repo(tmp_path, monkeypatch, profile={'precheck': 'definitely-not-a-command-xyz'})
    monkeypatch.setattr(gate, '_own_check', _OWN_CHECK)
    monkeypatch.setattr(gate, 'deploy_precheck', _boom)

    first = claude_hook_gate_deploy_verdict('git push', root=str(repo))
    second = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert 'cached' not in first and 'cached' not in second


def test_when_git_cannot_name_the_tree_nothing_is_cached(monkeypatch):
    """git answers nothing — no cache at all: the gate checks every push, exactly as before
    the cache existed. The cache is never a reason to skip a check. (The hermetic stub is
    left standing here: it is git that cannot answer — an empty stdout for every call.)

    Search: no git no cache, git cannot answer, cache never a reason to skip
    """
    runs = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): runs.append(root) or [])

    claude_hook_gate_deploy_verdict('git push', root='.')
    second = claude_hook_gate_deploy_verdict('git push', root='.')

    assert 'cached' not in second and len(runs) == 2


def test_under_pytest_without_the_valve_the_home_cache_is_not_touched(tmp_path, monkeypatch):
    """The journal rule, the same one: a test run without the env valve caches nothing — the
    real `~/.cache` of whoever runs pytest stays untouched, even on a clean real tree.

    Search: pytest guard temporary home redirect, journal rule cache
    """
    repo = _git_repo(tmp_path, monkeypatch)
    monkeypatch.delenv(gate.CLAUDE_HOOK_GATE_DEPLOY_CACHE_DIR_ENV, raising=False)
    runs = []
    monkeypatch.setattr(gate, 'deploy_precheck', lambda root, skip=(): runs.append(root) or [])

    claude_hook_gate_deploy_verdict('git push', root=str(repo))
    second = claude_hook_gate_deploy_verdict('git push', root=str(repo))

    assert 'cached' not in second and len(runs) == 2


# --- Private: below all the public ones (rule/code_layout.md, §1) -----------------------

def _git_repo(tmp_path, monkeypatch, profile: dict | None = None):
    """A real git repo with one commit of one file — the cache keys on a real HEAD tree, so
    here git is put back for real and the cache folder is named into the test's directory.

    Search: real git repo temporary directory, cache env valve test fixture
    """
    monkeypatch.setattr(gate.subprocess, 'run', _REAL_RUN)
    monkeypatch.setenv(gate.CLAUDE_HOOK_GATE_DEPLOY_CACHE_DIR_ENV, str(tmp_path / 'gate-cache'))
    repo = tmp_path / 'repo'
    repo.mkdir()
    (repo / 'a.txt').write_text('one\n', encoding='utf-8')
    if profile is not None:
        (repo / '.clacoto').mkdir()
        (repo / '.clacoto' / 'dsh.json').write_text(json.dumps(profile), encoding='utf-8')

    _git(repo, 'init', '-q')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'one')

    return repo


def _git(repo, *args):
    """One git call in the test repo: identity and signing are local — what the machine's
    global config holds for a person takes no part in a test.

    Search: git identity local config, gpgsign hooks path off test
    """
    _REAL_RUN(['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t',
               '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
              check=True, capture_output=True)


def _boom(*args, **kwargs):
    raise AssertionError('checks called where the gate must stay silent')


def _profile_repo(tmp_path, profile: dict):
    """A fake repo with a real machine-local profile: `<root>/.clacoto/dsh.json`."""
    repo = tmp_path / 'repo'
    (repo / '.clacoto').mkdir(parents=True)
    (repo / '.clacoto' / 'dsh.json').write_text(json.dumps(profile), encoding='utf-8')
    return repo


def _run_fake(root, calls, rc=0, out=''):
    """A substitution of `subprocess.run`: git names the fake root, anything else is the
    precheck run — its argv and kwargs land in `calls`, its answer is `rc`/`out`."""
    def fake(cmd, **kwargs):
        calls.append((list(cmd), kwargs))
        if cmd[0] == 'git':
            return subprocess.CompletedProcess(cmd, 0, stdout=str(root), stderr='')
        return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr='')

    return fake


def _git_root(stdout, calls=None, returncode=0):
    """A substitution of `subprocess.run(['git','-C',here,'rev-parse',…])`: the root in `stdout`, the calls — in `calls`."""
    def fake(cmd, **kwargs):
        if calls is not None:
            calls.append(list(cmd))

        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr='')

    return fake



@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """No valve in the environment; instead of live git — a substitution that rides into the
    command's directory; no own-code judge — these tests exercise the marks, the root parsing
    and the in-process path, and the judge tests put the real chooser back themselves."""
    monkeypatch.delenv(PASS, raising=False)
    monkeypatch.setattr(gate.subprocess, 'run', _git_root(''))
    monkeypatch.setattr(gate, '_own_check', lambda where: None)


def _standalone_repo(tmp_path, monkeypatch, *, depends_on_layer: bool = False):
    """A repository outside the ecosystem, committed on its own branch: its own pyproject,
    its own `src/`, a conftest that does not adopt the base isolation — the shape the gate
    held a push of. With the flag, the dependency names the layer instead: the single
    difference between the two, so a verdict that moves comes from that line alone.

    Search: standalone repo fixture for the push gate, a repo without the base isolation

    Real `git`, real cache valve — the same contract `_git_repo` keeps, because these three
    tests run the layer's actual precheck over the tree, with no stub between the gate and it.
    """
    monkeypatch.setattr(gate.subprocess, 'run', _REAL_RUN)
    monkeypatch.setenv(gate.CLAUDE_HOOK_GATE_DEPLOY_CACHE_DIR_ENV, str(tmp_path / 'gate-cache'))
    repo = tmp_path / ('attached' if depends_on_layer else 'standalone')
    (repo / 'src').mkdir(parents=True)
    (repo / 'src' / 'notes.py').write_text('"""The notes: kept."""\n\nVALUE = 1\n', encoding='utf-8')
    (repo / 'src' / 'notes_test.py').write_text('def test_value():\n    assert 1\n', encoding='utf-8')
    (repo / 'conftest.py').write_text('# no plugin adopted here\n', encoding='utf-8')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "notes-app"\ndependencies = ['
        + ('"clacoto>=0.1.0"' if depends_on_layer else '"fastapi>=0.110"') + ']\n', encoding='utf-8')

    _git(repo, 'init', '-q', '-b', 'main')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'the app on its own')

    return repo
