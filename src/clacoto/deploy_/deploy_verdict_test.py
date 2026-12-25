"""Tests of the kept verdict: one record per content of a commit, never for a folder with changes."""
import subprocess

import pytest

from clacoto.deploy_.deploy_verdict import (DEPLOY_VERDICT_DIR_ENV, DEPLOY_VERDICT_REPORT_LINES,
                                            deploy_verdict_get, deploy_verdict_put)


def test_a_record_is_read_back_by_the_same_commit(repo):
    """Nothing before the check, the outcome and the end of its report after it."""
    assert deploy_verdict_get(repo) == {}
    long = '\n'.join(f'line {n}' for n in range(DEPLOY_VERDICT_REPORT_LINES + 5))
    assert deploy_verdict_put(repo, stopped=3, report=long, by='test')

    kept = deploy_verdict_get(repo)

    assert (kept['stopped'], kept['by'], kept['clean']) == (3, 'test', True)
    assert kept['report'].splitlines()[0] == 'line 5'


def test_a_worktree_shares_the_record_and_another_repository_does_not(repo, tmp_path):
    """A landing checks a linked worktree; a copy with the same files is another repository."""
    _git(repo, 'worktree', 'add', '-q', '--detach', str(tmp_path / 'linked'))
    subprocess.run(['git', 'clone', '-q', str(repo), str(tmp_path / 'copy')], check=True, capture_output=True)
    deploy_verdict_put(tmp_path / 'linked', stopped=0)

    assert deploy_verdict_get(repo)['stopped'] == 0
    assert deploy_verdict_get(tmp_path / 'copy') == {}


def test_uncommitted_changes_are_never_recorded(repo):
    """The checks read the folder; what they saw is not what the commit holds. Untracked files do not count."""
    (repo / 'new.txt').write_text('x', encoding='utf-8')
    assert deploy_verdict_put(repo, stopped=0)
    (repo / 'a.txt').write_text('changed', encoding='utf-8')

    assert not deploy_verdict_put(repo, stopped=1)
    assert (deploy_verdict_get(repo)['stopped'], deploy_verdict_get(repo)['clean']) == (0, False)


def test_a_broken_record_and_a_folder_without_git_answer_nothing(repo, tmp_path):
    """Whatever cannot be read is "nobody checked it", never an exception into a hook."""
    deploy_verdict_put(repo, stopped=0)
    for one in (tmp_path / 'records').iterdir():
        one.write_text('{', encoding='utf-8')

    assert deploy_verdict_get(repo) == {}
    assert deploy_verdict_get(tmp_path) == {} and not deploy_verdict_put(tmp_path, stopped=0)


def test_under_pytest_without_a_folder_nothing_is_written(repo, monkeypatch):
    """A test run never writes into the home folder of the person."""
    monkeypatch.delenv(DEPLOY_VERDICT_DIR_ENV)

    assert not deploy_verdict_put(repo, stopped=0) and deploy_verdict_get(repo) == {}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository with one commit, the records in the folder of the test."""
    monkeypatch.setenv(DEPLOY_VERDICT_DIR_ENV, str(tmp_path / 'records'))
    root = tmp_path / 'repo'
    root.mkdir()
    (root / 'a.txt').write_text('one', encoding='utf-8')
    _git(root, 'init', '-q')
    _git(root, 'add', 'a.txt')
    _git(root, 'commit', '-qm', 'one')
    return root


def _git(root, *args):
    subprocess.run(['git', '-C', str(root), '-c', 'user.email=t@t', '-c', 'user.name=t', '-c', 'commit.gpgsign=false',
                    '-c', 'core.hooksPath=/dev/null', *args], check=True, capture_output=True)
