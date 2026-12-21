"""Tests for `git_commit_diff_master`: what will go to the ship — offline.

git walks only local repositories in tmp_path: raw/numstat formats are given by git itself,
the module parses them. The comparison link and report — on stub outputs and ready
dicts; the test touches no network or live repositories.
"""
import subprocess

import pytest

from clacoto_tools.git_ import git_commit_diff_master as m


@pytest.fixture
def repo(tmp_path):
    """origin + clone: `master` with the base, `feature` with a change of text, binary,
    migration, Dockerfile and a gitlink submodule; both branches pushed."""
    origin, work, lib = tmp_path / 'origin.git', tmp_path / 'work', tmp_path / 'lib'
    _git(tmp_path, 'init', '-q', '--bare', '-b', 'master', str(origin))
    _git(tmp_path, 'init', '-q', '-b', 'main', str(lib))
    _git(lib, 'config', 'user.email', 't@t')
    _git(lib, 'config', 'user.name', 't')
    _commit(lib, {'lib.txt': 'lib\n'}, 'lib: init')
    _git(tmp_path, 'clone', '-q', str(origin), str(work))
    _git(work, 'config', 'user.email', 't@t')
    _git(work, 'config', 'user.name', 't')
    _commit(work, {'app.py': 'a\nb\nc\n'}, 'init: base')
    _git(work, 'push', '-q', 'origin', 'master')
    _git(work, 'checkout', '-qb', 'feature')
    _commit(work, {'app.py': 'a\nX\nc\nd\n', 'migrations/v1_add_x.py': 'x\ny\nz\n',
                   'Dockerfile': 'FROM img\n', 'bin.dat': b'\x00\x01\x02'},
            'feature: build the ship check')
    # gitlink without submodule machinery: mode 160000 in the index — exactly what git sees.
    _git(work, 'update-index', '--add', '--cacheinfo',
         f'160000,{_git(lib, "rev-parse", "HEAD").strip()},sub')
    _git(work, 'commit', '-qm', 'feature: touched the submodule')
    _git(work, 'push', '-qu', 'origin', 'feature')
    return work


def test_view_lists_commits_files_and_flags(repo):
    """Commits, raw/numstat parsing and flags: text, binary, migration, build, submodule."""
    view = m.git_commit_diff_master(branch='feature', base='master', root=str(repo))
    assert view['branch'] == 'feature' and view['base'] == 'master'
    assert view['ahead'] == 2 and view['behind'] == 0
    assert [c['subject'] for c in view['commits']] == \
        ['feature: touched the submodule', 'feature: build the ship check']
    assert view['merge_base'] == _git(repo, 'rev-parse', 'master').strip()[:7]

    files = {f['path']: f for f in view['files']}
    assert (files['app.py']['added'], files['app.py']['removed']) == (2, 1)
    assert files['bin.dat']['binary'] is True and files['bin.dat']['added'] == 0
    assert files['sub']['submodule'] is True

    assert {fl['kind'] for fl in view['flags']} == {'migrations', 'build', 'submodules'}
    mig = next(fl for fl in view['flags'] if fl['kind'] == 'migrations')
    assert mig['paths'] == ['migrations/v1_add_x.py']

    assert view['totals']['files'] == 5 and view['totals']['removed'] == 1
    assert view['totals']['added'] == sum(f['added'] for f in view['files'])
    # origin is a local path: no http link comes out, an empty string is more honest than 404.
    assert view['link'] == ''


def test_defaults_take_current_branch_and_first_found_base(repo):
    """Without arguments: branch — current, base — the first found, `origin/master`."""
    view = m.git_commit_diff_master(root=str(repo))
    assert view['branch'] == 'feature' and view['base'] == 'origin/master'


def test_behind_when_base_ran_ahead(repo):
    """A commit into the base: `behind` nonzero, the report warns you are checking the wrong thing."""
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, {'base.txt': 'base\n'}, 'master: base moved on')
    _git(repo, 'push', '-q', 'origin', 'master')
    _git(repo, 'checkout', '-q', 'feature')

    view = m.git_commit_diff_master(branch='feature', base='master', root=str(repo))
    assert view['behind'] == 1 and view['ahead'] == 2
    assert '⚠ base moved ahead' in m.git_commit_diff_master_report(view)


def test_runtime_when_no_base_found(tmp_path):
    """Neither master nor main in the repo — RuntimeError right away, not a broken `..HEAD` argument."""
    solo = tmp_path / 'solo'
    _git(tmp_path, 'init', '-q', '-b', 'solo', str(solo))
    _commit(solo, {'a.txt': 'a\n'}, 'init')
    with pytest.raises(RuntimeError, match='no base found'):
        m.git_commit_diff_master(root=str(solo))


def test_link_forms_ssh_https_and_fallbacks(monkeypatch):
    """Link: ssh-remote → https, GitHub — directly, GitLab — via `/-`, foreign — empty."""
    cases = [
        ('git@github.com:org/repo.git\n',
         'https://github.com/org/repo/compare/aaa1111...bbb2222'),
        ('https://github.com/org/repo\n',
         'https://github.com/org/repo/compare/aaa1111...bbb2222'),
        ('git@gitlab.com:group/proj.git\n',
         'https://gitlab.com/group/proj/-/compare/aaa1111...bbb2222'),
        ('https://gitlab.com/group/proj.git\n',
         'https://gitlab.com/group/proj/-/compare/aaa1111...bbb2222'),
        ('svn://svn.corp/repo\n', ''),
    ]
    for raw, want in cases:
        monkeypatch.setattr(m, '_git', lambda *args, _raw=raw: _raw)
        got = m.git_commit_diff_master_link('aaa1111', 'bbb2222', '.')
        assert got == want, raw


def test_report_words_every_block():
    """Report in words: header, link, warning, commits with truncation, files, flags."""
    view = {'branch': 'feature/x', 'base': 'origin/master',
            'merge_base': 'bbb2222', 'head': 'aaa1111', 'ahead': 2, 'behind': 1,
            'link': 'https://github.com/o/r/compare/bbb2222...aaa1111',
            'commits': [{'sha': 'aaa1111', 'subject': 'x' * 80},
                        {'sha': 'bbb2222', 'subject': 'commit_: fix'}],
            'files': [{'path': 'bin.png', 'added': 0, 'removed': 0,
                       'binary': True, 'submodule': False},
                      {'path': 'clacoto', 'added': 0, 'removed': 0,
                       'binary': False, 'submodule': True},
                      {'path': 'a/b.py', 'added': 5, 'removed': 2,
                       'binary': False, 'submodule': False}],
            'totals': {'files': 3, 'added': 5, 'removed': 2},
            'flags': [{'kind': 'migrations', 'why': 'will apply to the live database',
                       'paths': ['migrations/1.py']}]}
    text = m.git_commit_diff_master_report(view)
    lines = text.splitlines()

    assert 'ahead 2' in lines[0] and 'behind 1' in lines[0]
    assert 'view in browser: https://github.com/o/r/compare' in text
    assert '⚠ base moved ahead' in text
    assert f'  aaa1111  {"x" * 72}' in lines and 'x' * 73 not in text
    assert '  total: 3 files, +5 −2' in lines
    assert '    bin.png  binary' in lines
    assert '    clacoto (submodule)' in lines
    assert '    a/b.py  +5 −2' in lines
    assert '⚠ migrations: will apply to the live database' in lines
    assert '      · migrations/1.py' in lines


def test_report_quiet_when_link_absent_and_base_fresh():
    """Empty link and behind=0 — neither a "view in browser" line nor a warning."""
    view = {'branch': 'br', 'base': 'master', 'merge_base': 'bbb2222',
            'head': 'aaa1111', 'ahead': 1, 'behind': 0, 'link': '',
            'commits': [], 'files': [], 'totals': {'files': 0, 'added': 0, 'removed': 0},
            'flags': []}
    text = m.git_commit_diff_master_report(view)
    assert 'view in browser' not in text and 'base moved' not in text


def test_matches_plain_and_broken_regex():
    """Flag by path: a normal regex searches, a broken one — not a match, not a crash."""
    assert m._matches('migrations/', 'a/migrations/b.py') is True
    assert m._matches('migrations/', 'a/b.py') is False
    assert m._matches('([', 'x') is False


def _git(cwd, *argv):
    got = subprocess.run(['git', *argv], cwd=str(cwd), capture_output=True, text=True)
    assert got.returncode == 0, (argv, got.stderr)
    return got.stdout


def _commit(work, files: dict, msg: str):
    for name, blob in files.items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob if isinstance(blob, bytes) else blob.encode())
    _git(work, 'add', '-A')
    _git(work, 'commit', '-qm', msg)
