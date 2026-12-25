"""Tests of `deploy_test_removed`: vanished test functions, offline in temporary repositories.

Every repository here is a real `git` repository under `tmp_path`; nothing imports the test
modules it writes — the check reads them as git content and parses them with `ast`.
"""
import subprocess
from pathlib import Path

import clacoto.deploy_.deploy_test_removed as tr
from clacoto.deploy_.deploy_precheck import deploy_precheck


def test_a_removed_test_holds_the_deploy_with_its_file_and_ready_line(tmp_path):
    """A test present in the base and gone from the head is a stop naming it and the line."""
    repo = _repo(tmp_path, {
        'tests/test_sample.py': ('def test_kept():\n    assert 1\n\n'
                                 'def test_gone():\n    assert 1\n'),
    })
    _write(repo, 'tests/test_sample.py', 'def test_kept():\n    assert 1\n')
    _commit(repo, 'drop a test')

    found = tr.deploy_test_removed_findings(repo, base='main')

    assert len(found) == 1
    assert found[0]['check'] == tr.DEPLOY_TEST_REMOVED_CHECK
    assert found[0]['level'] == tr.DEPLOY_TEST_REMOVED_STOP
    assert found[0]['where'] == 'tests/test_sample.py'
    assert 'test_gone' in found[0]['what']
    assert 'Removes test: test_gone' in found[0]['what']
    assert 'test_kept' not in found[0]['what']


def test_a_moved_test_is_no_removal(tmp_path):
    """The same test name in another file or folder is still standing in the head."""
    repo = _repo(tmp_path, {
        'tests/test_old.py': 'def test_moved():\n    assert 1\n',
    })
    (repo / 'tests' / 'test_old.py').unlink()
    _write(repo, 'tests/nested/test_new.py', 'def test_moved():\n    assert 1\n')
    _commit(repo, 'move a test')

    assert tr.deploy_test_removed_findings(repo, base='main') == []


def test_a_renamed_test_is_still_a_removal(tmp_path):
    """A new name in the same diff does not excuse the old name: only the message can."""
    repo = _repo(tmp_path, {
        'tests/test_sample.py': 'def test_old():\n    assert 1\n',
    })
    _write(repo, 'tests/test_sample.py', 'def test_new():\n    assert 1\n')
    _commit(repo, 'rename a test')

    found = tr.deploy_test_removed_findings(repo, base='main')

    assert len(found) == 1 and 'test_old' in found[0]['what']


def test_the_removal_named_in_a_commit_message_is_allowed(tmp_path):
    """`Removes test: <name>[, <name>...]` in any commit of the range allows the removal."""
    repo = _repo(tmp_path, {
        'tests/test_sample.py': ('def test_a():\n    assert 1\n\n'
                                 'def test_b():\n    assert 1\n'),
    })
    _write(repo, 'tests/test_sample.py', '# no tests left\n')
    _commit(repo, 'drop two tests', body='Removes test: test_a, test_b')

    assert tr.deploy_test_removed_findings(repo, base='main') == []


def test_a_deleted_file_is_allowed_by_all_of_path(tmp_path):
    """`Removes test: all of <path>` covers the deleted file; without it the tests stop."""
    repo = _repo(tmp_path, {
        'tests/test_gone.py': ('def test_a():\n    assert 1\n\n'
                               'def test_b():\n    assert 1\n'),
    })
    (repo / 'tests' / 'test_gone.py').unlink()
    _commit(repo, 'delete the test file')

    found = tr.deploy_test_removed_findings(repo, base='main')
    assert {one['what'].split('`')[1] for one in found} == {'test_a', 'test_b'}
    assert any('Removes test: all of tests/test_gone.py' in one['what'] for one in found)

    _amend(repo, 'name the deleted file', body='Removes test: all of tests/test_gone.py')
    assert tr.deploy_test_removed_findings(repo, base='main') == []


def test_all_of_path_does_not_cover_a_file_that_still_exists(tmp_path):
    """`all of <path>` is for a deleted file, not a shortcut for dropping one test."""
    repo = _repo(tmp_path, {
        'tests/test_sample.py': ('def test_kept():\n    assert 1\n\n'
                                 'def test_gone():\n    assert 1\n'),
    })
    _write(repo, 'tests/test_sample.py', 'def test_kept():\n    assert 1\n')
    _commit(repo, 'drop one test', body='Removes test: all of tests/test_sample.py')

    found = tr.deploy_test_removed_findings(repo, base='main')
    assert len(found) == 1 and 'test_gone' in found[0]['what']


def test_a_class_test_is_named_class_colon_colon_test(tmp_path):
    """A method of a test class counts, and its name is `Class::test` in the finding."""
    repo = _repo(tmp_path, {
        'tests/test_sample.py': ('class TestThing:\n'
                                 '    def test_item(self):\n'
                                 '        assert 1\n'),
    })
    _write(repo, 'tests/test_sample.py', 'class TestThing:\n    pass\n')
    _commit(repo, 'drop a class test')

    found = tr.deploy_test_removed_findings(repo, base='main')
    assert len(found) == 1
    assert 'TestThing::test_item' in found[0]['what']
    assert 'Removes test: TestThing::test_item' in found[0]['what']

    _amend(repo, 'name the class test', body='Removes test: TestThing::test_item')
    assert tr.deploy_test_removed_findings(repo, base='main') == []


def test_a_test_file_that_does_not_parse_says_so_and_blocks(tmp_path):
    """A broken test module is a stop of its own, never a silent pass."""
    repo = _repo(tmp_path, {
        'tests/test_sample.py': 'def test_ok():\n    assert 1\n',
    })
    _write(repo, 'tests/test_sample.py', 'def test_ok(:\n    assert 1\n')
    _commit(repo, 'break the test module')

    found = tr.deploy_test_removed_findings(repo, base='main')

    assert len(found) == 1
    assert found[0]['level'] == tr.DEPLOY_TEST_REMOVED_STOP
    assert found[0]['where'] == 'tests/test_sample.py'
    assert 'does not parse' in found[0]['what']


def test_a_markdown_file_named_like_a_test_is_not_a_test(tmp_path):
    """`docs/rule/pattern_test.md` is prose: only `.py` files are parsed as test modules."""
    repo = _repo(tmp_path, {
        'docs/rule/pattern_test.md': '# A rule\n\nSome prose.\n',
    })
    _write(repo, 'docs/rule/pattern_test.md', '# A rule\n\nOther prose.\n')
    _commit(repo, 'edit a rule page')

    assert tr.deploy_test_removed_findings(repo, base='main') == []


def test_no_test_file_touched_costs_nothing(tmp_path, monkeypatch):
    """A change touching no test file returns no rows without walking or parsing the tree."""
    repo = _repo(tmp_path, {
        'tests/test_sample.py': 'def test_kept():\n    assert 1\n',
        'src/app.py': 'VALUE = 1\n',
    })
    _write(repo, 'src/app.py', 'VALUE = 2\n')
    _commit(repo, 'touch no test')

    def boom(*_args, **_kwargs):
        raise AssertionError('the tree was walked although no test file was touched')

    monkeypatch.setattr(tr, 'file_walk', boom)
    monkeypatch.setattr(tr, '_test_removed_allowed', boom)
    assert tr.deploy_test_removed_findings(repo, base='main') == []


def test_the_check_is_wired_into_deploy_precheck(tmp_path):
    """`deploy_precheck --only test_removed` runs it and reports the stop."""
    repo = _repo(tmp_path, {
        'tests/test_sample.py': ('def test_kept():\n    assert 1\n\n'
                                 'def test_gone():\n    assert 1\n'),
    })
    _write(repo, 'tests/test_sample.py', 'def test_kept():\n    assert 1\n')
    _commit(repo, 'drop a test')

    found = deploy_precheck(repo, only=('test_removed',), base='main')

    assert [one['check'] for one in found] == ['test_removed']
    assert found[0]['level'] == 'stop' and 'test_gone' in found[0]['what']


def test_commit_messages_are_visible_in_a_detached_landing_worktree(tmp_path):
    """The landing runs precheck from a clean detached worktree: its range still names tests."""
    repo = _repo(tmp_path, {
        'tests/test_sample.py': ('def test_kept():\n    assert 1\n\n'
                                 'def test_gone():\n    assert 1\n'),
    })
    _write(repo, 'tests/test_sample.py', 'def test_kept():\n    assert 1\n')
    _commit(repo, 'drop a test', body='Removes test: test_gone')
    clean = tmp_path / 'clean'
    _git(repo, 'worktree', 'add', '--detach', str(clean), 'HEAD')

    assert deploy_precheck(clean, only=('test_removed',), base='main') == []


def _repo(tmp_path, files: dict) -> Path:
    """A sandbox git repository with a `main` base and a `feature` branch checked out."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    for rel, text in files.items():
        _write(repo, rel, text)
    _commit(repo, 'base')
    _git(repo, 'checkout', '-q', '-b', 'feature')
    return repo


def _write(repo: Path, rel: str, text: str) -> None:
    """Write one file of the sandbox repository, creating its folders."""
    spot = repo / rel
    spot.parent.mkdir(parents=True, exist_ok=True)
    spot.write_text(text, encoding='utf-8')


def _commit(repo: Path, subject: str, body: str = '') -> None:
    """Commit the tree with an optional body line, in the sandbox only."""
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', _message(subject, body))


def _amend(repo: Path, subject: str, body: str = '') -> None:
    """Rewrite the last sandbox commit message, keeping its tree."""
    _git(repo, 'commit', '--amend', '-q', '-m', _message(subject, body))


def _message(subject: str, body: str) -> str:
    """A commit message: subject, then the optional body after a blank line."""
    return subject + (f'\n\n{body}' if body else '')


def _git(cwd, *args):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=str(cwd), capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
