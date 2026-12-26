"""Tests of `deploy_conflict`: markers and unmerged paths, offline, in temporary repositories.

Everything runs on a real `git` in `tmp_path` — the unmerged index cannot be faked without it —
and nothing touches the network: a bare origin is enough, a merge conflict is made between two
local branches. The check is a leaf, so the fixtures here build trees, not mocks.
"""
import subprocess
from pathlib import Path

from clacoto.deploy_.deploy_conflict import (DEPLOY_CONFLICT_CHECK, DEPLOY_CONFLICT_STOP,
                                             deploy_conflict_findings)


def test_a_marker_left_in_a_file_holds_the_deploy(tmp_path):
    """A file beginning a line with `<<<<<<<` is a broken artifact: stop, with its line."""
    repo = _repo(tmp_path)
    (repo / 'app' / 'note.py').write_text('"""Notes."""\n<<<<<<< HEAD\na = 1\n=======\n'
                                          'b = 1\n>>>>>>> feature\n', encoding='utf-8')

    found = deploy_conflict_findings(repo, files=['app/note.py'])

    assert [one['level'] for one in found] == [DEPLOY_CONFLICT_STOP]
    assert found[0]['check'] == DEPLOY_CONFLICT_CHECK
    assert found[0]['where'] == 'app/note.py:2'
    assert '<<<<<<<' in found[0]['what']


def test_a_marker_must_start_the_line(tmp_path):
    """Code quoting the marker as text is not a merge: `print('<<<<<<<')` stays quiet."""
    repo = _repo(tmp_path)
    (repo / 'app' / 'note.py').write_text('"""Notes."""\nprint("<<<<<<< here")\nx = 1\n',
                                          encoding='utf-8')

    assert deploy_conflict_findings(repo, files=['app/note.py']) == []


def test_prose_quoting_one_side_is_not_a_merge(tmp_path):
    """⚠ One marker line is a quote, not a conflict: the docs of this check, a patch sample in
    a guide — they name the shape, and a check that stopped them would be wrong on its own
    repository. A half-merge always leaves both ends."""
    repo = _repo(tmp_path)
    (repo / 'docs').mkdir(parents=True)
    (repo / 'docs' / 'merge.md').write_text('A conflict opens with the line\n<<<<<<< HEAD\n'
                                           'and closes with the other one.\n', encoding='utf-8')

    assert deploy_conflict_findings(repo, files=['docs/merge.md']) == []


def test_the_marker_pair_of_the_other_shape_counts(tmp_path):
    """diff3 style with the base section: open, `|||||||`, close — both ends are there."""
    repo = _repo(tmp_path)
    (repo / 'app' / 'note.py').write_text('<<<<<<< HEAD\na = 1\n||||||| base\na = 0\n'
                                          '=======\nb = 1\n>>>>>>> feature\n', encoding='utf-8')

    found = deploy_conflict_findings(repo, files=['app/note.py'])

    assert len(found) == 1 and found[0]['where'] == 'app/note.py:1'


def test_a_prose_heading_rule_is_not_a_marker(tmp_path):
    """`=======` underlines a heading in Markdown: watched, the check would cry in every docs
    file — that is why it is out of the marker set."""
    repo = _repo(tmp_path)
    (repo / 'notes.md').write_text('Title\n=======\n\nA section\n---------\n', encoding='utf-8')

    assert deploy_conflict_findings(repo, files=['notes.md']) == []


def test_several_markers_of_one_file_are_one_row(tmp_path):
    """A file caught mid-merge carries many markers: one finding, the rest as a count —
    the same file named eight times teaches nothing and buries the other checks."""
    repo = _repo(tmp_path)
    (repo / 'app' / 'note.py').write_text(
        '<<<<<<< HEAD\n1\n=======\n2\n>>>>>>> b\n<<<<<<< HEAD\n3\n=======\n4\n>>>>>>> b\n',
        encoding='utf-8')

    found = deploy_conflict_findings(repo, files=['app/note.py'])

    assert len(found) == 1 and found[0]['where'].endswith(':1')
    assert '+3 more' in found[0]['what']


def test_an_unmerged_path_of_the_index_holds_the_deploy(tmp_path):
    """A merge that was never finished: the index names the file, and the row says so."""
    repo = _repo(tmp_path, conflicted=True)

    found = deploy_conflict_findings(repo, files=[])

    assert [one['level'] for one in found] == [DEPLOY_CONFLICT_STOP]
    assert found[0]['where'] == 'app/note.py'
    assert 'unmerged in the index' in found[0]['what']


def test_the_index_is_asked_even_without_a_file_list(tmp_path):
    """⚠ An empty file list is "the deploy moves no code", not "ask nothing": an unmerged
    index is a fact about the repository, and it deploys with the push all the same."""
    repo = _repo(tmp_path, conflicted=True)

    assert len(deploy_conflict_findings(repo, files=[])) == 1


def test_without_a_file_list_the_tracked_tree_is_read(tmp_path):
    """`files=None` — every path the index tracks: a marker committed long ago is still found."""
    repo = _repo(tmp_path)
    (repo / 'app' / 'old.py').write_text('<<<<<<< HEAD\n=======\n>>>>>>> feature\n',
                                         encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'the marker went in')

    found = deploy_conflict_findings(repo)

    assert [one['where'] for one in found] == ['app/old.py:1']


def test_a_clean_repository_gives_nothing(tmp_path):
    """No markers, no unmerged paths — an empty answer, not a note: the check ran."""
    repo = _repo(tmp_path)

    assert deploy_conflict_findings(repo) == []


def test_a_tree_that_is_not_a_repository_says_so(tmp_path):
    """Git cannot answer — a message about the check (`level` empty), never a finding and
    never a silent pass that looks like cleanliness."""
    found = deploy_conflict_findings(tmp_path / 'nowhere')

    assert len(found) == 1 and found[0]['level'] == ''
    assert 'not a git repository' in found[0]['what']


def test_a_binary_file_is_not_read_for_markers(tmp_path):
    """A NUL in the first block means bytes, not text: a matching byte run is not evidence
    of a merge, and a false stop here costs the check its authority everywhere else."""
    repo = _repo(tmp_path)
    (repo / 'app' / 'blob.bin').write_bytes(b'<<<<<<<\n>>>>>>>\n\x00\x01\x02rest\n')

    assert deploy_conflict_findings(repo, files=['app/blob.bin']) == []


def test_a_file_over_the_ceiling_is_left_alone(tmp_path, monkeypatch):
    """The size ceiling is a contract of cheapness: a generated dump is not where a merge
    happened, and reading one would price the whole-tree pass."""
    repo = _repo(tmp_path)
    (repo / 'app' / 'dump.txt').write_text('<<<<<<<\n>>>>>>>\n' + 'a' * 5000, encoding='utf-8')
    monkeypatch.setattr('clacoto.deploy_.deploy_conflict.DEPLOY_CONFLICT_MAX_BYTES', 1000)

    assert deploy_conflict_findings(repo, files=['app/dump.txt']) == []


def test_a_missing_or_unreadable_path_is_quiet(tmp_path):
    """A departing path whose file is already gone (deleted in the same change, a rename)
    is not a finding of this check."""
    repo = _repo(tmp_path)

    assert deploy_conflict_findings(repo, files=['app/gone.py', 'app/../outside.py']) == []


# --- Private: below all the public ones (rule/code_layout.md, §1) -----------------------

def _repo(tmp_path: Path, conflicted: bool = False) -> Path:
    """A real repository with one committed file; with the flag, a merge left unresolved.

    The conflict is made of two branches changing the same line: `git merge` then stops with
    the file unmerged in the index, exactly the state a push must not carry.
    """
    repo = tmp_path / 'repo'
    (repo / 'app').mkdir(parents=True)
    _git(repo, 'init', '-q', '-b', 'main')
    (repo / 'app' / 'note.py').write_text('value = 1\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')

    if conflicted:
        (repo / 'app' / 'note.py').write_text('value = 2\n', encoding='utf-8')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-qm', 'ours')
        _git(repo, 'checkout', '-q', '-b', 'theirs', 'HEAD~1')
        (repo / 'app' / 'note.py').write_text('value = 3\n', encoding='utf-8')
        _git(repo, 'add', '-A')
        _git(repo, 'commit', '-qm', 'theirs')
        _git_fail(repo, 'merge', '-q', 'main')

    return repo


def _git(repo: Path, *args: str) -> str:
    """One local git call: the test's own identity, no hooks, no network, no signature."""
    proc = subprocess.run(['git', '-c', 'user.email=t@users.noreply.github.com',
                           '-c', 'user.name=t', '-c', 'commit.gpgsign=false',
                           '-c', 'core.hooksPath=/dev/null', *args],
                          cwd=str(repo), capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f'{args}: {proc.stderr}'
    return proc.stdout


def _git_fail(repo: Path, *args: str) -> None:
    """A git call expected to fail: an unfinished merge answers 1, and that is the state."""
    proc = subprocess.run(['git', '-c', 'user.email=t@users.noreply.github.com',
                           '-c', 'user.name=t', '-c', 'commit.gpgsign=false',
                           '-c', 'core.hooksPath=/dev/null', *args],
                          cwd=str(repo), capture_output=True, text=True, check=False)
    assert proc.returncode != 0, f'{args} was expected to stop: {proc.stdout}'
