"""Checks for git_commit: identity of the ahead set, message shape, staged, last touch, patch-id."""
import re
import subprocess

import pytest

from clacoto_tools.git_ import git_commit as m


def test_ahead_carries_identity_and_message(repo):
    """The ahead set reads sha, author/committer identity and the full message."""
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'b.txt', 'two\n', 'feature: two', body='Why: it is needed.')
    [one] = m.git_commit_ahead(repo, 'master')
    assert one['author_email'] == 'author@example.com' and one['committer_email'] == 'author@example.com'
    assert one['author_name'] == 'Test Author' and one['message'].startswith('feature: two')
    assert 'Why: it is needed.' in one['message']
    assert m.git_commit_ahead(repo, 'master', head='master') == []


def test_ahead_reverse_is_oldest_first(repo):
    """reverse=True gives the commits oldest first."""
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'b.txt', 'two\n', 'feature: two')
    _commit(repo, 'c.txt', 'three\n', 'feature: three')
    subjects = [one['message'].splitlines()[0] for one in m.git_commit_ahead(repo, 'master', reverse=True)]
    assert subjects == ['feature: two', 'feature: three']


def test_identity_env_reads_the_config(repo):
    """The four GIT_* variables come from user.name/user.email; nothing else leaves."""
    _git(repo, 'config', 'user.name', 'Owner')
    _git(repo, 'config', 'user.email', 'owner@users.noreply.github.com')
    env = m.git_commit_identity_env(repo)
    assert env == {'GIT_AUTHOR_NAME': 'Owner', 'GIT_AUTHOR_EMAIL': 'owner@users.noreply.github.com',
                   'GIT_COMMITTER_NAME': 'Owner', 'GIT_COMMITTER_EMAIL': 'owner@users.noreply.github.com'}


def test_identity_env_empty_when_unreadable(tmp_path):
    """No name or e-mail — an empty dict, the identity is not invented."""
    _init(tmp_path)
    _git(tmp_path, 'config', 'user.name', '')
    _git(tmp_path, 'config', 'user.email', '')
    assert m.git_commit_identity_env(tmp_path) == {}


def test_shape_measures_subject_and_blank_line():
    """A long subject and a glued body are measured; a clean message is intact."""
    assert m.git_commit_shape('mod: short\n\nbody') == []
    found = m.git_commit_shape('mod: ' + 'long ' * 20 + '\nglued')
    kinds = [one['kind'] for one in found]
    assert kinds == ['subject-long', 'body-glued']
    assert found[0]['max'] == 72 and found[0]['length'] > 72


def test_shape_flags_non_latin_only_with_a_regex():
    """The language rule is passed in; without it no language judgement is made."""
    cyrillic = re.compile(r'[\u0400-\u04FF]')
    subject = '\u041f\u0440\u0430\u0432\u043a\u0430'
    assert m.git_commit_shape(subject) == []
    assert m.git_commit_shape(subject, non_latin=cyrillic) == [{'kind': 'subject-non-latin'}]


def test_last_touch_and_staged(repo):
    """The last touch names who and what; staged lists what goes into the commit."""
    assert m.git_commit_last_touch(repo, 'a.txt') == 'Test Author: init: one'
    assert m.git_commit_last_touch(repo, 'new.txt') == ''
    (repo / 'b.txt').write_text('two\n')
    _git(repo, 'add', 'b.txt')
    assert m.git_commit_staged(repo) == ['b.txt']
    assert 'b.txt' in m.git_commit_staged_diff(repo, 'b.txt')


def test_patch_id_finds_the_same_change_under_another_sha(repo):
    """A cherry-picked twin carries the patch-id of its original; another change — another id."""
    _git(repo, 'checkout', '-qb', 'feature')
    _commit(repo, 'b.txt', 'two\n', 'feature: two')
    original = _git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-qb', 'twin', 'master')
    _git(repo, 'cherry-pick', original)
    twin = _git(repo, 'rev-parse', 'HEAD')
    _git(repo, 'checkout', '-qb', 'other', 'master')
    _commit(repo, 'c.txt', 'three\n', 'other: three')

    ids = m.git_commit_patch_ids(repo, [original, twin, _git(repo, 'rev-parse', 'HEAD')])

    assert ids[original] != '' and ids[original] == ids[twin]
    assert ids[_git(repo, 'rev-parse', 'HEAD')] not in (ids[original], '')


def test_patch_id_of_a_merge_is_empty_and_an_unknown_sha_raises(repo):
    """A merge carries no patch of its own — no id; a sha git cannot show raises."""
    _git(repo, 'checkout', '-qb', 'side')
    _commit(repo, 's.txt', 'side\n', 'side: side')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'm.txt', 'main\n', 'main: main')
    _git(repo, 'merge', '-q', '--no-ff', '-m', 'merge: both', 'side')

    assert m.git_commit_patch_id(repo, _git(repo, 'rev-parse', 'HEAD')) == ''
    with pytest.raises(RuntimeError):
        m.git_commit_patch_id(repo, 'dead' * 10)


@pytest.fixture
def repo(tmp_path):
    """A repo on master with one commit."""
    _init(tmp_path)
    _commit(tmp_path, 'a.txt', 'one\n', 'init: one')
    return tmp_path


def _git(cwd, *args):
    got = subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args],
                         cwd=str(cwd), capture_output=True, text=True)
    assert got.returncode == 0, (args, got.stderr)
    return got.stdout.strip()


def _init(repo):
    subprocess.run(['git', '-c', 'init.defaultBranch=master', 'init', '-q'],
                   cwd=str(repo), check=True, capture_output=True)


def _commit(repo, name, text, message, body=''):
    (repo / name).write_text(text, encoding='utf-8')
    _git(repo, 'add', name)
    full = message if not body else f'{message}\n\n{body}'
    _git(repo, 'commit', '-qm', full)
