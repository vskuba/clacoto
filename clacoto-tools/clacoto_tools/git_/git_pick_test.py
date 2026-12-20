"""Checks for git_pick: a clean pick, an empty skip, a conflict aborted, an additive one resolved,
a regen callback finishing what the mechanical resolver cannot."""
import subprocess

from pathlib import Path

import pytest

from clacoto_tools.git_ import git_pick as m


def test_clean_pick_applies_the_commit(repo):
    """A pick with no conflict lands the commit and reports no resolved hunks."""
    sha = _branch_change(repo, 'b.txt', 'two\n', 'feature: two')
    got = m.git_pick_apply(repo, sha)
    assert got == {'status': 'picked', 'resolved_hunks': 0, 'regenerated': []}
    assert (repo / 'b.txt').read_text() == 'two\n'


def test_empty_pick_is_skipped(repo):
    """A change already applied under another sha is skipped, not failed."""
    sha = _branch_change(repo, 'a.txt', 'two\n', 'feature: two')
    (repo / 'a.txt').write_text('two\n')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'master: the same change')
    got = m.git_pick_apply(repo, sha)
    assert got['status'] == 'empty'
    assert _git(repo, 'rev-parse', '--verify', '--quiet', 'CHERRY_PICK_HEAD', check=False) == ''


def test_conflict_aborts_and_reports(repo):
    """Both sides changed the same line — the pick is aborted and the report names the file."""
    sha = _branch_change(repo, 'a.txt', 'feature side\n', 'feature: edit')
    (repo / 'a.txt').write_text('master side\n')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'master: edit the same line')
    with pytest.raises(RuntimeError) as bad:
        m.git_pick_apply(repo, sha)
    assert 'a.txt' in str(bad.value)
    assert _git(repo, 'rev-parse', '--verify', '--quiet', 'CHERRY_PICK_HEAD', check=False) == ''
    assert (repo / 'a.txt').read_text() == 'master side\n'


def test_additive_conflict_is_auto_resolved(repo):
    """Both sides appended their own line — the union is taken and the pick continues."""
    sha = _branch_change(repo, 'a.txt', 'one\nfeature line\n', 'feature: append')
    (repo / 'a.txt').write_text('one\nmaster line\n')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'master: append')
    got = m.git_pick_apply(repo, sha)
    assert got['status'] == 'picked' and got['resolved_hunks'] >= 1
    assert (repo / 'a.txt').read_text() == 'one\nmaster line\nfeature line\n'
    assert _git(repo, 'status', '--porcelain') == ''


def test_regen_callback_finishes_a_conflict_the_resolver_cannot(repo):
    """A regen callback that rewrites the conflicted file: the pick continues, files named."""
    sha = _branch_change(repo, 'a.txt', 'feature side\n', 'feature: edit')
    (repo / 'a.txt').write_text('master side\n')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'master: edit the same line')

    def regen(where):
        (Path(where) / 'a.txt').write_text('regenerated\n')
        return ['a.txt']

    got = m.git_pick_apply(repo, sha, regen=regen)
    assert got['status'] == 'picked' and got['regenerated'] == ['a.txt']
    assert (repo / 'a.txt').read_text() == 'regenerated\n'
    assert _git(repo, 'status', '--porcelain') == ''
    assert _git(repo, 'rev-parse', '--verify', '--quiet', 'CHERRY_PICK_HEAD', check=False) == ''


def test_regen_refusal_keeps_the_original_abort_and_report(repo):
    """A callback returning None changes nothing: the pick aborts with the conflict report."""
    sha = _branch_change(repo, 'a.txt', 'feature side\n', 'feature: edit')
    (repo / 'a.txt').write_text('master side\n')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'master: edit the same line')
    with pytest.raises(RuntimeError) as bad:
        m.git_pick_apply(repo, sha, regen=lambda where: None)
    assert 'a.txt' in str(bad.value)
    assert (repo / 'a.txt').read_text() == 'master side\n'
    assert _git(repo, 'rev-parse', '--verify', '--quiet', 'CHERRY_PICK_HEAD', check=False) == ''


def test_regen_that_leaves_markers_is_not_trusted(repo):
    """A callback naming files but leaving conflict markers behind: the pick still aborts."""
    sha = _branch_change(repo, 'a.txt', 'feature side\n', 'feature: edit')
    (repo / 'a.txt').write_text('master side\n')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'master: edit the same line')
    with pytest.raises(RuntimeError):
        m.git_pick_apply(repo, sha, regen=lambda where: ['a.txt'])
    assert (repo / 'a.txt').read_text() == 'master side\n'
    assert _git(repo, 'rev-parse', '--verify', '--quiet', 'CHERRY_PICK_HEAD', check=False) == ''


def test_regen_error_does_not_replace_the_conflict_report(repo):
    """A raising callback is a refusal: the pick aborts with git's words, not the callback's."""
    sha = _branch_change(repo, 'a.txt', 'feature side\n', 'feature: edit')
    (repo / 'a.txt').write_text('master side\n')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'master: edit the same line')

    def regen(where):
        raise RuntimeError('generator exploded')

    with pytest.raises(RuntimeError) as bad:
        m.git_pick_apply(repo, sha, regen=regen)
    assert 'generator exploded' not in str(bad.value)
    assert 'a.txt' in str(bad.value)
    assert _git(repo, 'rev-parse', '--verify', '--quiet', 'CHERRY_PICK_HEAD', check=False) == ''


def test_conflicts_counts_the_markers(repo):
    """A conflicted pick lists the unmerged file with its hunk count before the abort."""
    sha = _branch_change(repo, 'a.txt', 'feature side\n', 'feature: edit')
    (repo / 'a.txt').write_text('master side\n')
    _git(repo, 'add', 'a.txt')
    _git(repo, 'commit', '-qm', 'master: edit')
    _git(repo, 'cherry-pick', sha, check=False)
    conflicts = m.git_pick_conflicts(repo)
    assert conflicts == [('a.txt', 1)]
    m.git_pick_abort(repo)


@pytest.fixture
def repo(tmp_path):
    """A repo on master with a.txt = one."""
    subprocess.run(['git', '-c', 'init.defaultBranch=master', 'init', '-q'],
                   cwd=str(tmp_path), check=True, capture_output=True)
    (tmp_path / 'a.txt').write_text('one\n')
    _git(tmp_path, 'add', 'a.txt')
    _git(tmp_path, 'commit', '-qm', 'init: one')
    return tmp_path


def _branch_change(repo, name, text, message):
    """A commit on a side branch off master; returns its sha, the checkout back on master."""
    _git(repo, 'checkout', '-qb', 'feature')
    (repo / name).write_text(text)
    _git(repo, 'add', name)
    _git(repo, 'commit', '-qm', message)
    sha = _git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-q', 'master')
    return sha


def _git(cwd, *args, check=True):
    got = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                          '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
                         cwd=str(cwd), capture_output=True, text=True)
    if check:
        assert got.returncode == 0, (args, got.stderr)
    return got.stdout.strip()
