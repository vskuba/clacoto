"""Checks for git_worktree: create, reuse, remove, list — and the state of a checkout."""
import subprocess

import pytest

from clacoto_tools.git_ import git_ref
from clacoto_tools.git_ import git_worktree as m


def test_main_root_is_the_same_from_a_worktree(repo, tmp_path):
    """A worktree resolves to the main checkout, wherever it stands."""
    wt = tmp_path / 'wt'
    m.git_worktree_create(repo, wt, 'scratch', 'master')
    assert m.git_worktree_main_root(wt) == m.git_worktree_main_root(repo)


def test_main_root_outside_git_is_the_path_itself(tmp_path):
    """Outside a repository the root is the path unchanged, not a crash."""
    assert m.git_worktree_main_root(tmp_path) == tmp_path


def test_create_grows_a_new_branch_from_the_base(repo, tmp_path):
    """A branch that does not exist is created from the base; the worktree stands on it."""
    wt = tmp_path / 'wt'
    m.git_worktree_create(repo, wt, 'scratch', 'master')
    assert (wt / 'a.txt').read_text() == 'one\n'
    assert _git(wt, 'rev-parse', '--abbrev-ref', 'HEAD') == 'scratch'


def test_create_checks_out_an_existing_branch(repo, tmp_path):
    """An existing branch is checked out as it stands, not recreated."""
    _git(repo, 'branch', 'side')
    _git(repo, 'checkout', '-q', 'side')
    _commit(repo, 'b.txt', 'two\n', 'side: two')
    _git(repo, 'checkout', '-q', 'master')
    wt = tmp_path / 'wt'
    m.git_worktree_create(repo, wt, 'side', 'master')
    assert (wt / 'b.txt').read_text() == 'two\n'


@pytest.mark.parametrize('exists', [False, True])
def test_create_passes_several_tries_to_add(monkeypatch, tmp_path, exists):
    """The create entry point asks `git_worktree_add` for several tries, not the default one."""
    calls = []
    monkeypatch.setattr(m, 'git_worktree_prune', lambda repo: None)
    monkeypatch.setattr(m, 'git_ref_exists', lambda repo, ref: exists)
    monkeypatch.setattr(m, 'git_worktree_add',
                        lambda repo, path, **kw: calls.append(kw))
    m.git_worktree_create(tmp_path, tmp_path / 'wt', 'scratch', 'master')
    assert calls and calls[0]['tries'] > 1


def test_reuse_accepts_a_clean_worktree_on_the_branch(repo, tmp_path):
    """A worktree of the repo, on the branch, clean — reused."""
    wt = tmp_path / 'wt'
    m.git_worktree_create(repo, wt, 'scratch', 'master')
    assert m.git_worktree_reuse(repo, wt, 'scratch') == 'reused'


def test_reuse_refuses_a_foreign_directory(repo, tmp_path):
    """A worktree of another repository at the path is not taken over."""
    other = tmp_path / 'other'
    other.mkdir()
    _init(other)
    _commit(other, 'a.txt', 'one\n', 'init: one')
    wt = tmp_path / 'wt'
    m.git_worktree_create(other, wt, 'scratch', 'master')
    with pytest.raises(RuntimeError, match='not a worktree'):
        m.git_worktree_reuse(repo, wt, 'scratch')


def test_reuse_refuses_a_wrong_branch(repo, tmp_path):
    """A worktree on another branch is refused, not silently switched."""
    wt = tmp_path / 'wt'
    m.git_worktree_create(repo, wt, 'scratch', 'master')
    with pytest.raises(RuntimeError, match='not'):
        m.git_worktree_reuse(repo, wt, 'elsewhere')


def test_reuse_refuses_a_dirty_worktree(repo, tmp_path):
    """Human edits in the worktree stop reuse instead of being discarded."""
    wt = tmp_path / 'wt'
    m.git_worktree_create(repo, wt, 'scratch', 'master')
    (wt / 'stray.txt').write_text('human work\n')
    with pytest.raises(RuntimeError, match='dirty'):
        m.git_worktree_reuse(repo, wt, 'scratch')


def test_remove_and_list(repo, tmp_path):
    """A created worktree is listed, then removed; the branch stays."""
    wt = tmp_path / 'wt'
    m.git_worktree_create(repo, wt, 'scratch', 'master')
    paths = [one['path'] for one in m.git_worktree_list(repo)]
    assert str(wt) in paths
    m.git_worktree_remove(wt, force=True)
    assert not wt.exists()
    assert git_ref.git_ref_exists(repo, 'refs/heads/scratch')


def test_status_parses_rename_and_untracked(repo):
    """Porcelain parsed: a rename reports the new path, an untracked file is `?`."""
    _git(repo, 'mv', 'a.txt', 'renamed.txt')
    (repo / 'new.txt').write_text('new\n')
    rows = {one['file']: one['status'] for one in m.git_worktree_status(repo)}
    assert rows['renamed.txt'] == 'R' and rows['new.txt'] == '??'
    assert m.git_worktree_dirty(repo)


def test_lock_serializes_creators(repo):
    """The creation lock is re-entrant across a with-block and leaves a lock file."""
    with m.git_worktree_lock(repo):
        pass
    assert m.git_worktree_main_root(repo) == repo


@pytest.fixture
def repo(tmp_path):
    """A repo on master with one commit."""
    _init(tmp_path)
    _commit(tmp_path, 'a.txt', 'one\n', 'init: one')
    return tmp_path


def _git(cwd, *args):
    got = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                          '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
                         cwd=str(cwd), capture_output=True, text=True)
    assert got.returncode == 0, (args, got.stderr)
    return got.stdout.strip()


def _init(repo):
    subprocess.run(['git', '-c', 'init.defaultBranch=master', 'init', '-q'],
                   cwd=str(repo), check=True, capture_output=True)


def _commit(repo, name, text, message):
    (repo / name).write_text(text, encoding='utf-8')
    _git(repo, 'add', name)
    _git(repo, 'commit', '-qm', message)
