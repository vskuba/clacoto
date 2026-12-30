"""
Tests of the deploy hook (`claude_hook_deploy`): the deploy marks and the root parsing — without
network and without git: `subprocess` and the record of the commit are substituted,
the repository is a dummy path in `tmp_path`.

Checked is what the hook stumbled on: the mark's position in the command (an echo with
`git push` inside an argument — not a deploy), the global options between `git` and `push`
(the `git -c a=b push` evasion), the repository actually checked (`cd`/`-C`/`--git-dir`/
`--work-tree` from the command itself, not the session directory), and the command valve
(a `PASS=1` prefix on the deploy segment — the hook's own environment never sees it).

Also checked is the record of the commit, on a real repository in `tmp_path`: checked, held, not checked
at all, uncommitted changes, a repository outside the ecosystem. The hook itself runs no check.
"""
import re
import subprocess
from pathlib import Path

import pytest

from clacoto.deploy_ import deploy_verdict
from clacoto.deploy_.deploy_verdict import DEPLOY_VERDICT_DIR_ENV, deploy_verdict_put
from clacoto.project import project
from clacoto.hook_.claude_hook import claude_hook_deploy as hook
from clacoto.hook_.claude_hook.claude_hook_deploy import (CLAUDE_HOOK_DEPLOY_MARKS,
                                                  claude_hook_deploy_verdict,
                                                  claude_hook_deploy_format,
                                                  claude_hook_deploy_marks)

PASS = 'CLAUDE_HOOK_DEPLOY_PASS'

# The real `subprocess.run`: the tests on a real repository need a real git.
_REAL_RUN = subprocess.run


def test_marks_recognize_deploy_forms():
    """Every regular deploy form is recognized: script, make, push, compose, ssh-prod."""
    for command in ('./deploy.sh', './deploy.sh --yes', 'make deploy', 'git push',
                    'git push origin master', 'git -C clacoto push', 'docker compose up -d',
                    'docker compose -f docker/ci.yml up -d', 'ssh user@prod docker compose up -d',
                    'ls && ./deploy.sh', 'git add -A; git push', 'FOO=1 git push'):
        assert claude_hook_deploy_marks(command), command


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
        assert claude_hook_deploy_marks(command), command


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
        assert claude_hook_deploy_marks(command), command


def test_marks_recognize_chained_commands_with_options():
    """A chained command: the mark stands after the separator, options and all."""
    for command in ('cd x && git -c a=b push', 'cd x; git --no-pager push',
                    'git add -A && git -c a=b -C sub push',
                    'ls || make -C sub deploy', 'FOO=1 git -c a=b push',
                    'cd x && CLAUDE_HOOK_DEPLOY_PASS=1 git -c a=b push'):
        assert claude_hook_deploy_marks(command), command


def test_options_do_not_make_a_non_deploy_a_deploy():
    """⚠ A permissive "any dash token" would catch these: a branch named push is not a push."""
    for command in ('git checkout -b push', 'git switch -c push', 'git branch -D push',
                    'git -c a=b status', 'git -C dir status', 'git --no-pager log',
                    'make -C sub clean', 'docker --context prod compose ps',
                    'ssh -p 2222 staging docker compose up -d'):
        assert claude_hook_deploy_marks(command) == '', command


def test_marks_stay_quiet_on_everything_else():
    """Not a deploy — empty: the hook stands on every `Bash` and has no right to make noise on `ls`."""
    for command in ('ls', 'git status', 'git commit -m push', 'git pushy', 'digit push',
                    'docker compose up', 'npm run build', 'cat deploy.sh', 'make coffee'):
        assert claude_hook_deploy_marks(command) == '', command


def test_mark_inside_argument_is_not_deploy():
    """⚠ The historical self-blocking: an `echo` with `git push` inside an argument — not a deploy."""
    assert claude_hook_deploy_marks('echo "git push" | tee log') == ''
    assert claude_hook_deploy_marks('python -m x --cmd "./deploy.sh"') == ''


def test_mark_after_separator_and_in_case_insensitive():
    """The mark searches for a command after separators and case-insensitively — as the shell does."""
    assert claude_hook_deploy_marks('git push')
    assert claude_hook_deploy_marks('git status\ngit push')
    assert claude_hook_deploy_marks('a || git push')
    assert claude_hook_deploy_marks('GIT PUSH')


def test_not_deploy_never_runs_prechecks(monkeypatch):
    """No mark — no checks at all: two seconds of precheck on every `ls` is not a check but a brake."""
    monkeypatch.setattr(deploy_verdict, 'deploy_verdict_get', _boom)

    verdict = claude_hook_deploy_verdict('pytest -q', root='.')

    assert verdict == {'deploy': False, 'stopped': 0, 'why': '', 'root': '', 'valve': '', 'report': '',
                       'checked': False}


def test_valve_releases_without_prechecks(monkeypatch):
    """The valve of one command: the deploy is recognized, no checks, `why` names the variable."""
    monkeypatch.setenv(PASS, '1')
    monkeypatch.setattr(deploy_verdict, 'deploy_verdict_get', _boom)

    verdict = claude_hook_deploy_verdict('git push', root='.')

    assert verdict['deploy'] is True and verdict['stopped'] == 0
    assert PASS in verdict['why'] and verdict['valve'] == 'env'


def test_command_valve_releases_the_deploy_segment(monkeypatch):
    """⚠ The unreachable valve: a `PASS=1` prefix on the push itself releases the hook.

    The hook process inherits the Claude Code environment, not the command's — the prefix
    never reaches `os.environ`, so the hook reads it from the command text.
    """
    monkeypatch.setattr(deploy_verdict, 'deploy_verdict_get', _boom)

    for command in (f'{PASS}=1 git push', f'{PASS}=1 git -c a=b push origin master',
                    f'cd sub && {PASS}=1 git push', f'FOO=1 {PASS}=1 git push',
                    f'{PASS}=1 ./deploy.sh', f'git add -A && {PASS}=1 git push'):
        verdict = claude_hook_deploy_verdict(command, root='.')

        assert verdict['deploy'] is True and verdict['stopped'] == 0, command
        assert verdict['valve'] == 'command' and PASS in verdict['why'], command


def test_command_valve_on_another_segment_does_not_release(monkeypatch):
    """⚠ The valve must lead the deploy itself: `PASS=1 ls && git push` is not a released push."""
    _kept(monkeypatch, stopped=1, report='a.py:3 cyrillic name')

    for command in (f'{PASS}=1 ls && git push', f'git push && {PASS}=1 ls',
                    f'echo {PASS}=1 && git push', f'git push {PASS}=1'):
        verdict = claude_hook_deploy_verdict(command, root='.')

        assert verdict['stopped'] == 1 and verdict['valve'] == '', command


def test_command_valve_empty_value_does_not_release(monkeypatch):
    """An empty assignment is an unset variable in the shell — the two valve forms agree."""
    _kept(monkeypatch, stopped=1, report='a.py:3 cyrillic name')

    verdict = claude_hook_deploy_verdict(f'{PASS}= git push', root='.')

    assert verdict['stopped'] == 1 and verdict['valve'] == ''


def test_command_valve_release_is_visible_in_the_allow_output(monkeypatch):
    """The bypass is reported: the hook answers `allow` with the valve named, not silence."""
    monkeypatch.setattr(deploy_verdict, 'deploy_verdict_get', _boom)

    answer = hook.claude_hook_deploy(
        {'tool_name': 'Bash', 'tool_input': {'command': f'{PASS}=1 git push'}, 'cwd': '.'})

    out = answer['hookSpecificOutput']
    assert out['hookEventName'] == 'PreToolUse'
    assert out['permissionDecision'] == 'allow'
    assert PASS in out['permissionDecisionReason']


def test_env_valve_release_stays_silent(monkeypatch):
    """The environment form is the human's own setting — the former silent pass is unchanged."""
    monkeypatch.setenv(PASS, '1')
    monkeypatch.setattr(deploy_verdict, 'deploy_verdict_get', _boom)

    assert hook.claude_hook_deploy(
        {'tool_name': 'Bash', 'tool_input': {'command': 'git push'}, 'cwd': '.'}) == {}


def test_clean_deploy_passes(monkeypatch):
    """A deploy with no holding findings passes; `why` carries the mark and the checked root."""

    verdict = claude_hook_deploy_verdict('./deploy.sh', root='.')

    assert verdict['deploy'] is True and verdict['stopped'] == 0
    assert 'deploy mark' in verdict['why']


def test_root_is_repo_of_command_not_of_session(monkeypatch):
    """⚠ `cd` into a submodule before a push: that is what must be checked — git is called with this directory."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_deploy_verdict('cd sub && git push', root='/session')

    assert verdict['root'] == '/real/sub'
    assert calls and calls[0][1:3] == ['-C', '/session/sub']


def test_root_last_change_of_directory_wins(monkeypatch):
    """A chain of cd: the last change is taken — the command will run where the shell stopped."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/deep', calls))

    verdict = claude_hook_deploy_verdict('cd a && cd deeper && git push', root='.')

    assert verdict['root'] == '/real/deep'
    assert calls[0][1:3] == ['-C', 'a/deeper']


def test_root_explicit_dash_capital_c(monkeypatch):
    """An explicit `git -C <directory>` — the same parsing as `cd`."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/py', calls))

    verdict = claude_hook_deploy_verdict('git -C clacoto push', root='.')

    assert verdict['root'] == '/real/py'
    assert calls[0][1:3] == ['-C', 'clacoto']


def test_root_dash_c_survives_other_global_options(monkeypatch):
    """`-C` among other global options still names the repository of the push."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/py', calls))

    verdict = claude_hook_deploy_verdict('git -c a=b -C clacoto --no-pager push', root='.')

    assert verdict['root'] == '/real/py'
    assert calls[0][1:3] == ['-C', 'clacoto']


def test_root_last_dash_c_wins(monkeypatch):
    """Several `-C`: git chdirs through them left to right — the last one names the place."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/deep', calls))

    verdict = claude_hook_deploy_verdict('git -C a -C b push', root='/session')

    assert verdict['root'] == '/real/deep'
    assert calls[0][1:3] == ['-C', '/session/a/b']


def test_root_work_tree_names_the_checked_tree(monkeypatch):
    """`--work-tree` is the tree the checks read — it wins over the session directory."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/tree', calls))

    verdict = claude_hook_deploy_verdict('git --work-tree=/tree push', root='/session')

    assert verdict['root'] == '/real/tree'
    assert calls[0][1:3] == ['-C', '/tree']


def test_root_git_dir_dot_git_rises_to_the_parent(monkeypatch):
    """`--git-dir=<repo>/.git` — the tree is the parent of the `.git` directory."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/repo', calls))

    verdict = claude_hook_deploy_verdict('git --git-dir=/repo/.git push', root='/session')

    assert verdict['root'] == '/real/repo'
    assert calls[0][1:3] == ['-C', '/repo']


def test_root_git_dir_bare_is_taken_as_it_stands(monkeypatch):
    """A bare repository (`--git-dir=repo.git`) has no tree to rise from — the git dir itself."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/repo.git', calls))

    verdict = claude_hook_deploy_verdict('git --git-dir /repo.git push', root='/session')

    assert verdict['root'] == '/real/repo.git'
    assert calls[0][1:3] == ['-C', '/repo.git']


def test_root_git_dir_relative_resolves_after_dash_c(monkeypatch):
    """A relative `--git-dir` resolves against the directory the preceding `-C` established."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_deploy_verdict('git -C sub --git-dir=.git push', root='/session')

    assert verdict['root'] == '/real/sub'
    assert calls[0][1:3] == ['-C', '/session/sub']


def test_root_quotes_stripped(monkeypatch):
    """The path's quotes are parsed: the path goes to git without them."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_deploy_verdict("cd 'sub' && git push", root='.')

    assert calls[0][1:3] == ['-C', 'sub']


def test_root_falls_back_when_git_says_no(monkeypatch):
    """Outside a git tree (or git did not start) — the command's own directory is checked."""
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('', returncode=1))

    verdict = claude_hook_deploy_verdict('cd sub && ./deploy.sh', root='/session')

    assert verdict['root'] == '/session/sub'


def test_root_pushd_moves_working_directory(monkeypatch):
    """`pushd` is also a cd: the push will happen in the directory pushd named; a relative one — against the hook's directory."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/web', calls))

    verdict = claude_hook_deploy_verdict(
        'pushd web && git add -A && git commit -m x && git push -q origin HEAD', root='/session')

    assert verdict['root'] == '/real/web'
    assert calls[0][1:3] == ['-C', '/session/web']


def test_root_cd_semicolon_moves_working_directory(monkeypatch):
    """`cd <dir>;` is also a cd: the separator kind does not change the repository choice."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/sub', calls))

    verdict = claude_hook_deploy_verdict('cd sub; git push', root='/session')

    assert verdict['root'] == '/real/sub'
    assert calls[0][1:3] == ['-C', '/session/sub']


def test_root_cd_after_push_does_not_move_the_check(monkeypatch):
    """⚠ A cd after the push is no longer the push's directory: `git push && cd other` is checked in the session directory."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/session', calls))

    verdict = claude_hook_deploy_verdict('git push && cd other', root='/session')

    assert verdict['root'] == '/real/session'
    assert calls[0][1:3] == ['-C', '/session']


def test_root_without_cd_stays_at_session_directory(monkeypatch):
    """Neither cd nor `-C` — the session's repository: the former behavior is unchanged."""
    calls = []
    monkeypatch.setattr(hook.subprocess, 'run', _git_root('/real/session', calls))

    verdict = claude_hook_deploy_verdict(
        'git add -A && git commit -m x && git push -q origin HEAD', root='/session')

    assert verdict['root'] == '/real/session'
    assert calls[0][1:3] == ['-C', '/session']


def test_format_empty_when_nothing_stops():
    """Nothing holds — nothing said: an empty string both on a clean deploy and on a non-deploy."""
    assert claude_hook_deploy_format({'deploy': False, 'stopped': 0, 'found': [],
                                      'why': '', 'root': ''}) == ''
    assert claude_hook_deploy_format({'deploy': True, 'stopped': 0, 'found': [],
                                      'why': 'clean', 'root': 'r'}) == ''


def test_format_names_count_valve_and_why(monkeypatch):
    """Held — the note names the stop-finding count, the reason, and the valve by name."""
    _kept(monkeypatch, stopped=1, report='a.py:3 cyrillic name')

    verdict = claude_hook_deploy_verdict('git push', root='.')
    text = claude_hook_deploy_format(verdict)

    assert 'stop findings — 1' in text and PASS in text
    assert 'cyrillic name' in text
    assert 'prefix the deploy command itself' in text     # the reachable form is the one named


def test_each_mark_is_a_compiling_pattern():
    """The mark list is short and checkable: every mark compiles on its own; no-assert."""
    for one in CLAUDE_HOOK_DEPLOY_MARKS:
        re.compile(one)


def test_the_event_answers_on_a_harmless_command():
    """The hook shape: an ordinary command — a silent answer, git is not jerked."""
    assert hook.claude_hook_deploy(
        {'tool_name': 'Bash', 'tool_input': {'command': 'ls'}, 'cwd': '.'}) == {}
    assert hook.claude_hook_deploy({}) == {}
    assert hook.claude_hook_deploy(None) == {}


def test_the_card_says_what_the_wiring_says():
    """The card must agree with hooks.json and the valve the hook reads."""
    assert hook.HOOK['event'] == 'PreToolUse'
    assert hook.HOOK['matcher'] == 'Bash'
    assert hook.HOOK['kind'] == 'gate'
    assert hook.HOOK['valve'] == hook.CLAUDE_HOOK_DEPLOY_PASS


# --- The record of the commit: the hook reads it and runs nothing ------------------


def test_the_hook_runs_no_check(repo):
    """The only programs the hook starts are git reading the place and the state of the repository."""
    started = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(subprocess, 'run', lambda argv, **kw: started.append(argv[0]) or _REAL_RUN(argv, **kw))
        assert claude_hook_deploy_verdict('git push', root=str(repo))['stopped'] == 1
    assert started and set(started) == {'git'}


def test_an_unchecked_commit_is_held_with_the_command_that_checks_it(repo):
    """No record: the push stops, and the note names the command and the repository."""
    answer = hook.claude_hook_deploy({'tool_input': {'command': 'git push'}, 'cwd': str(repo)})

    assert answer['permissionDecision'] == 'deny'
    assert 'nobody checked this commit' in answer['permissionDecisionReason']
    assert f'cct deploy_.deploy_precheck {repo}' in answer['permissionDecisionReason']


def test_a_checked_commit_goes_through_until_the_next_one(repo):
    """The record belongs to one commit: a new commit has to be checked again."""
    assert deploy_verdict_put(repo, stopped=0, by='test')
    assert claude_hook_deploy_verdict('git push', root=str(repo))['stopped'] == 0

    (repo / 'a.txt').write_text('two\n', encoding='utf-8')
    _git(repo, 'commit', '-qam', 'two')
    assert claude_hook_deploy_verdict('git push', root=str(repo))['stopped'] == 1


def test_the_kept_findings_hold_the_push(repo):
    """The findings of the check are shown as they were kept."""
    deploy_verdict_put(repo, stopped=2, report='a.py:3 cyrillic name', by='test')

    verdict = claude_hook_deploy_verdict('git push', root=str(repo))

    assert (verdict['stopped'], verdict['checked']) == (2, True)
    assert 'stop findings — 2' in claude_hook_deploy_format(verdict)
    assert 'a.py:3 cyrillic name' in claude_hook_deploy_format(verdict)


def test_uncommitted_changes_matter_only_to_what_carries_the_folder(repo):
    """A push carries commits; `./deploy.sh` carries the folder with everything in it."""
    deploy_verdict_put(repo, stopped=0, by='test')
    (repo / 'a.txt').write_text('changed\n', encoding='utf-8')

    assert claude_hook_deploy_verdict('git push', root=str(repo))['stopped'] == 0
    assert claude_hook_deploy_verdict('./deploy.sh', root=str(repo))['stopped'] == 1


def test_a_standalone_repo_passes_the_hook(repo):
    """A repository outside the ecosystem has nobody to write a record: the push goes through."""
    (repo / '.clacoto' / 'dsh.json').write_text('{"clacoto_conventions": false}', encoding='utf-8')

    assert claude_hook_deploy_verdict('git push', root=str(repo))['stopped'] == 0


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A real repository of the ecosystem with one commit; the records go to the folder of the test."""
    monkeypatch.undo()
    monkeypatch.delenv(PASS, raising=False)
    monkeypatch.setenv(DEPLOY_VERDICT_DIR_ENV, str(tmp_path / 'records'))
    repo = tmp_path / 'repo'
    (repo / '.clacoto').mkdir(parents=True)
    (repo / '.clacoto' / 'dsh.json').write_text('{"clacoto_conventions": true}', encoding='utf-8')
    (repo / 'a.txt').write_text('one\n', encoding='utf-8')
    _git(repo, 'init', '-q')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'one')
    return repo


def test_root_uses_the_plugin_package_inside_the_git_top(tmp_path, monkeypatch):
    """A command in a plugin package reports the package root, not the shared git top."""
    plugins = tmp_path / 'plugins'
    plugin = plugins / 'alpha'
    (plugin / 'src').mkdir(parents=True)
    (plugin / '.clacoto').mkdir()
    (plugin / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')

    class Done:
        returncode = 0
        stdout = str(plugins) + '\n'
        stderr = ''

    monkeypatch.setattr(hook.subprocess, 'run', lambda *a, **kw: Done())
    assert hook._root_of('git push origin HEAD', str(plugin / 'src')) == str(plugin)


def test_root_answers_nested_pyproject_worktree_and_plugins(tmp_path, monkeypatch):
    """Real git: nested pyproject is not a project boundary; worktree and plugins answer their own root."""
    monkeypatch.undo()                    # the autouse fixture substitutes git; this test runs it for real
    repo = tmp_path / 'repo'
    (repo / '.clacoto').mkdir(parents=True)
    (repo / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (repo / 'backend' / 'src').mkdir(parents=True)
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    (repo / 'a.txt').write_text('one\n', encoding='utf-8')
    _git(repo, 'init', '-q')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')

    assert hook._root_of('git push origin HEAD', str(repo / 'backend' / 'src')) == str(repo.resolve())
    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    (worktree / 'backend' / 'src').mkdir(parents=True)
    assert hook._root_of('git push origin HEAD', str(worktree / 'backend' / 'src')) == \
        str(worktree.resolve())

    plugins = tmp_path / 'plugins'
    alpha = plugins / 'alpha'
    (alpha / 'src').mkdir(parents=True)
    (alpha / '.clacoto').mkdir()
    (alpha / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (alpha / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    beta = plugins / 'beta'
    (beta / 'src').mkdir(parents=True)
    (beta / '.claude-plugin').mkdir()
    (beta / '.claude-plugin' / 'plugin.json').write_text(
        '{"name": "beta", "version": "0.1.0"}\n', encoding='utf-8')
    (beta / 'pyproject.toml').write_text('[project]\nname = "beta"\n', encoding='utf-8')
    _git(plugins, 'init', '-q')
    _git(plugins, 'add', '-A')
    _git(plugins, 'commit', '-qm', 'base')

    assert hook._root_of('git push origin HEAD', str(alpha / 'src')) == str(alpha.resolve())
    assert hook._root_of('git push origin HEAD', str(beta / 'src')) == str(beta.resolve())


def _git(repo, *args):
    """One git call in the test repo: identity and signing are local — what the machine's
    global config holds for a person takes no part in a test.

    Search: git identity local config, gpgsign hooks path off test
    """
    _REAL_RUN(['git', '-C', str(repo), '-c', 'user.email=t@t', '-c', 'user.name=t',
               '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
              check=True, capture_output=True)


def _boom(*args, **kwargs):
    raise AssertionError('the record was read where the hook must stay silent')


def _kept(monkeypatch, stopped=0, report=''):
    """The record every commit has in this test."""
    monkeypatch.setattr(deploy_verdict, 'deploy_verdict_get',
                        lambda root: {'stopped': stopped, 'report': report, 'clean': True})


def _git_root(stdout, calls=None, returncode=0):
    """A substitution of `subprocess.run(['git','-C',here,'rev-parse',…])`: the root in `stdout`, the calls — in `calls`."""
    def fake(cmd, **kwargs):
        if calls is not None:
            calls.append(list(cmd))

        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr='')

    return fake


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """No valve in the environment, git is a substitution, every repository is a checked Clacoto project."""
    monkeypatch.delenv(PASS, raising=False)
    monkeypatch.setattr(hook.subprocess, 'run', _git_root(''))
    monkeypatch.setattr(project, 'project_is_clacoto', lambda root: True)
    _kept(monkeypatch)
