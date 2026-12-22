"""Checks for git_ref: the default branch, a refs snapshot and its compare, commits ahead."""
import subprocess

import pytest

from clacoto_tools.git_ import git_ref as m


def test_default_branch_follows_origin_head(repo):
    """origin/HEAD names the default; its LOCAL branch is the answer."""
    assert m.git_ref_default_branch(repo) == 'master'


def test_default_branch_falls_back_to_master_without_origin_head(tmp_path):
    """No origin/HEAD — the first of master/main stands in."""
    _init(tmp_path)
    _commit(tmp_path, 'a.txt', 'one\n', 'init: one')
    assert m.git_ref_default_branch(tmp_path) == 'master'


def test_default_branch_raises_when_none_exists(tmp_path):
    """No origin/HEAD and no master/main — a clear refusal, not a guess."""
    _init(tmp_path, branch='trunk')
    _commit(tmp_path, 'a.txt', 'one\n', 'init: one')
    with pytest.raises(RuntimeError, match='no default branch'):
        m.git_ref_default_branch(tmp_path)


def test_local_default_warns_when_named_branch_has_no_local_counterpart(repo):
    """origin/HEAD names a branch with no local ref — master stands in with a warning."""
    _git(repo, 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/ghost')
    name, warn = m.git_ref_local_default(repo)
    assert name == 'master' and 'no local branch' in warn


def test_branch_empty_on_detached_head(repo):
    """A detached HEAD has no branch — empty, not a crash."""
    _git(repo, 'checkout', '-q', '--detach')
    assert m.git_ref_branch(repo) == ''


def test_snapshot_and_compare_catch_a_moved_ref(repo):
    """A snapshot captures every ref; a compare names the one that moved."""
    before = m.git_ref_snapshot(repo)
    assert 'refs/heads/master' in before
    _commit(repo, 'a.txt', 'moved\n', 'default moves')
    after = m.git_ref_snapshot(repo)
    diff = m.git_ref_compare(before, after)
    assert diff['changed'] and diff['moved'] == ['refs/heads/master']
    assert diff['added'] == [] and diff['removed'] == []


def test_compare_names_added_and_removed_refs(repo):
    """A new branch is added, a deleted one removed."""
    before = m.git_ref_snapshot(repo)
    _git(repo, 'branch', 'side')
    after = m.git_ref_snapshot(repo)
    assert m.git_ref_compare(before, after)['added'] == ['refs/heads/side']
    _git(repo, 'branch', '-D', 'side')
    assert m.git_ref_compare(after, m.git_ref_snapshot(repo))['removed'] == ['refs/heads/side']


def test_ahead_lists_commits_oldest_first_with_subjects(repo):
    """The ahead set is what a landing brings, oldest first, sha and subject."""
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'b.txt', 'two\n', 'feature: two')
    _commit(repo, 'c.txt', 'three\n', 'feature: three')
    ahead = m.git_ref_ahead(repo, 'master')
    assert [one.split(' ', 1)[1] for one in ahead] == ['feature: two', 'feature: three']
    assert m.git_ref_ahead_shas(repo, 'master') == \
        _git(repo, 'rev-list', '--reverse', 'master..feature').split()


def test_is_ancestor_and_exists(repo):
    """A commit on master is an ancestor of HEAD; a made-up ref does not exist."""
    sha = _git(repo, 'rev-parse', 'HEAD')
    assert m.git_ref_is_ancestor(repo, sha, 'HEAD')
    assert m.git_ref_exists(repo, 'refs/heads/master')
    assert not m.git_ref_exists(repo, 'refs/heads/nope')
    assert m.git_ref_rev_parse(repo, 'master') == sha


def test_fast_forward_and_reset_hard(repo):
    """A scratch branch fast-forwards to the moved default; a diverged one is reset hard."""
    _git(repo, 'checkout', '-qb', 'scratch')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'a.txt', 'moved\n', 'default moves')
    tip = _git(repo, 'rev-parse', 'master')
    _git(repo, 'checkout', '-q', 'scratch')
    _commit(repo, 'b.txt', 'own\n', 'scratch: own work')
    m.git_ref_reset_hard(repo, 'master')
    assert _git(repo, 'rev-parse', 'HEAD') == tip
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'a.txt', 'again\n', 'default moves again')
    _git(repo, 'checkout', '-q', 'scratch')
    m.git_ref_fast_forward(repo, 'master')
    assert _git(repo, 'rev-parse', 'HEAD') == _git(repo, 'rev-parse', 'master')


def test_fast_forward_refuses_a_diverged_branch(repo):
    """A branch with its own commits while the default also moved cannot fast-forward."""
    _git(repo, 'checkout', '-qb', 'scratch')
    _commit(repo, 'b.txt', 'own\n', 'scratch: own work')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'a.txt', 'moved\n', 'default moves')
    _git(repo, 'checkout', '-q', 'scratch')
    with pytest.raises(RuntimeError):
        m.git_ref_fast_forward(repo, 'master')


@pytest.fixture
def repo(tmp_path):
    """A repo on master with one commit and origin/HEAD pointing at it."""
    _init(tmp_path)
    _commit(tmp_path, 'a.txt', 'one\n', 'init: one')
    _git(tmp_path, 'remote', 'add', 'origin', str(tmp_path / 'origin.git'))
    _git(tmp_path, 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/master')
    return tmp_path


def _git(cwd, *args):
    got = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                          '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
                         cwd=str(cwd), capture_output=True, text=True)
    assert got.returncode == 0, (args, got.stderr)
    return got.stdout.strip()


def _init(repo, branch='master'):
    subprocess.run(['git', '-c', f'init.defaultBranch={branch}', 'init', '-q'],
                   cwd=str(repo), check=True, capture_output=True)


def _commit(repo, name, text, message):
    (repo / name).write_text(text, encoding='utf-8')
    _git(repo, 'add', name)
    _git(repo, 'commit', '-qm', message)
