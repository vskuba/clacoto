"""Tests for `commit_scope`: who else is in the tree and what goes into the commit without a doc.

Only live git in tmp_path: porcelain and cached-diff are given by git itself, the module parses
and decides by them. The test touches no network or foreign directories.
"""
import subprocess

import pytest

from clacoto.commit_ import commit_scope as m


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Tree after shared history: a/one.py changed, c/ rename staged, b/new.py dropped
    and top.txt changed — the parallel shift is visible whole."""
    # An inherited GIT_CONFIG_COUNT would outrank the repo config and author the commit
    # under the launcher's identity; the fixture owns its author.
    monkeypatch.delenv('GIT_CONFIG_COUNT', raising=False)
    work = tmp_path / 'work'
    _git(tmp_path, 'init', '-q', '-b', 'master', str(work))
    _git(work, 'config', 'user.email', 't@t')
    _git(work, 'config', 'user.name', 't')
    for name in ('a/one.py', 'b/tracked.txt', 'c/old.py', 'top.txt'):
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{name}\n')
    _git(work, 'add', '-A')
    _git(work, 'commit', '-qm', 'init')
    with (work / 'a/one.py').open('a') as f:
        f.write('chuzhoe\n')
    (work / 'b/new.py').write_text('new\n')
    _git(work, 'mv', 'c/old.py', 'c/new.py')
    with (work / 'top.txt').open('a') as f:
        f.write('svoe\n')
    return work


def test_changes_show_status_area_and_last_touch(repo):
    """Porcelain parsed: status, rename path — the new one, area — the top layer,
    `last` — who and what touched the file last; order — by areas."""
    got = m.commit_scope_changes(str(repo))
    assert [c['file'] for c in got] == ['a/one.py', 'b/new.py', 'c/new.py', 'top.txt']
    by = {c['file']: c for c in got}

    assert by['a/one.py']['status'] == 'M' and by['a/one.py']['area'] == 'a'
    assert by['a/one.py']['last'] == 't: init'
    assert by['b/new.py']['status'] == '??' and by['b/new.py']['last'] == ''
    assert by['c/new.py']['status'] == 'R'
    assert by['c/new.py']['last'] == ''          # a new path has no history yet
    assert by['top.txt']['area'] == 'top.txt'    # a top-level file is its own area


def test_changes_clean_tree_is_empty(tmp_path):
    """Clean tree — empty list, not a single invented line."""
    work = tmp_path / 'clean'
    _git(tmp_path, 'init', '-q', '-b', 'master', str(work))
    _git(work, 'config', 'user.email', 't@t')
    _git(work, 'config', 'user.name', 't')
    (work / 'a.py').write_text('a\n')
    _git(work, 'add', '-A')
    _git(work, 'commit', '-qm', 'init')
    assert m.commit_scope_changes(str(work)) == []


@pytest.fixture
def staged(tmp_path):
    """Repository with a staged batch: two modules in src/, a root py outside src,
    the doc notes.md mentions only one module; src/module_three.py is not staged."""
    work = tmp_path / 'work'
    _git(tmp_path, 'init', '-q', '-b', 'master', str(work))
    _git(work, 'config', 'user.email', 't@t')
    _git(work, 'config', 'user.name', 't')
    (work / 'docs').mkdir()
    (work / 'docs/readme.md').write_text('readme\n')
    _git(work, 'add', '-A')
    _git(work, 'commit', '-qm', 'init')
    for path in ('src/module_one.py', 'src/module_two.py', 'src/module_three.py',
                 'root_mod.py'):
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text('code\n')
    (work / 'docs/notes.md').write_text('Changed module_one: Areas check.\n')
    _git(work, 'add', 'src/module_one.py', 'src/module_two.py', 'root_mod.py',
         'docs/notes.md')
    return work


def test_guard_flags_staged_module_without_doc(staged):
    """A hole — a staged src module whose name is in no staged .md;
    everything else (mentioned, outside src, not staged) — not a hole."""
    assert m.commit_scope_guard(str(staged)) == \
        [{'module': 'module_two', 'docs_touched': False}]


def test_guard_silent_when_doc_covers_all(staged):
    """A line about the second module appeared in the doc — no holes."""
    (staged / 'docs/notes.md').write_text('Changed module_one and module_two.\n')
    _git(staged, 'add', 'docs/notes.md')
    assert m.commit_scope_guard(str(staged)) == []


def test_guard_clean_repo_is_empty(tmp_path):
    """Nothing staged — and no holes."""
    work = tmp_path / 'clean'
    _git(tmp_path, 'init', '-q', '-b', 'master', str(work))
    _git(work, 'config', 'user.email', 't@t')
    _git(work, 'config', 'user.name', 't')
    (work / 'a.py').write_text('a\n')
    _git(work, 'add', '-A')
    _git(work, 'commit', '-qm', 'init')
    assert m.commit_scope_guard(str(work)) == []


def _git(cwd, *argv):
    got = subprocess.run(['git', *argv], cwd=str(cwd), capture_output=True, text=True)
    assert got.returncode == 0, (argv, got.stderr)
    return got.stdout
