"""Checks for git_conflict: every mechanical kind on a synthetic repo, and the refusals.

Each repository is a throwaway one in `tmp_path` with a real cherry-pick or merge conflict
raised by git itself; the resolver reads the stages, never commits, never continues. Git
identity comes from the environment, never from `git config`.
"""
import ast
import os
import subprocess

from pathlib import Path

import pytest

import clacoto_tools.git_.git_conflict as gc
from clacoto_tools.git_.git_conflict import git_conflict_format, git_conflict_resolve


# ————— the mechanical kinds, end to end —————

def test_registry_tail_dict_union(tmp_path):
    """Both sides appended an entry before the closing brace: the union keeps both, ast-clean."""
    repo = _conflicted(tmp_path,
                       "_CHECKS = {'a': f_a,\n           'b': f_b}\n",
                       "_CHECKS = {'a': f_a,\n           'b': f_b, 'commits': f_c}\n",
                       "_CHECKS = {'a': f_a,\n           'b': f_b, 'plugin': f_p}\n")

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    text = (repo / 'reg.py').read_text(encoding='utf-8')
    assert text == "_CHECKS = {'a': f_a,\n           'b': f_b, 'commits': f_c, 'plugin': f_p}\n"
    assert res['files'][0]['kinds'] == ['collection-tail']
    assert res['resolved_hunks'] == 1 and res['resolved'] == ['reg.py']
    ast.parse(text)
    # Nothing staged, committed or continued: the pick is still in progress, the index unmerged.
    assert _git(repo, 'rev-parse', '--verify', 'CHERRY_PICK_HEAD')
    assert _git(repo, 'ls-files', '-u')


def test_registry_tail_tuple_union(tmp_path):
    """A one-line tuple registry: both new names land before the closing parenthesis."""
    repo = _conflicted(tmp_path,
                       "ORDER = ('cyrillic', 'lint')\n",
                       "ORDER = ('cyrillic', 'lint', 'commits')\n",
                       "ORDER = ('cyrillic', 'lint', 'plugin')\n")

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    text = (repo / 'reg.py').read_text(encoding='utf-8')
    assert text == "ORDER = ('cyrillic', 'lint', 'commits', 'plugin')\n"
    assert res['files'][0]['kinds'] == ['collection-tail']


def test_registry_tail_multiline_entries(tmp_path):
    """Entries added across several lines before the closing token still union and parse."""
    repo = _conflicted(tmp_path,
                       "ORDER = ('a',\n         'b')\n",
                       "ORDER = ('a',\n         'b',\n         'c1',\n         'c2')\n",
                       "ORDER = ('a',\n         'b',\n         'd1')\n")

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    text = (repo / 'reg.py').read_text(encoding='utf-8')
    for entry in ("'a'", "'b'", "'c1'", "'c2'", "'d1'"):
        assert entry in text
    ast.parse(text)


def test_registry_tail_list_union(tmp_path):
    """A list registry's closing bracket: both appended items land before it."""
    repo = _conflicted(tmp_path,
                       "ITEMS = ['a', 'b']\n",
                       "ITEMS = ['a', 'b', 'c']\n",
                       "ITEMS = ['a', 'b', 'd']\n")

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    text = (repo / 'reg.py').read_text(encoding='utf-8')
    assert text == "ITEMS = ['a', 'b', 'c', 'd']\n"
    assert res['files'][0]['kinds'] == ['collection-tail']


def test_two_appended_functions_both_kept(tmp_path):
    """Each side appended its own test function at the same spot: both survive, ours first."""
    repo = _conflicted(tmp_path,
                       'def test_base():\n    assert 1\n',
                       'def test_base():\n    assert 1\n\n\ndef test_left():\n    assert 2\n',
                       'def test_base():\n    assert 1\n\n\ndef test_right():\n    assert 3\n')

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    text = (repo / 'reg.py').read_text(encoding='utf-8')
    assert res['files'][0]['kinds'] == ['additive']
    assert text.index('def test_left') < text.index('def test_right')
    assert 'assert 2' in text and 'assert 3' in text
    ast.parse(text)


def test_identical_addition_taken_once(tmp_path):
    """Both sides appended the same line: the union carries it once, not twice."""
    repo = _conflicted(tmp_path,
                       'x = 1\n',
                       'x = 1\nimport os\n',
                       'x = 1\nimport os\nimport sys\n')

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    text = (repo / 'reg.py').read_text(encoding='utf-8')
    assert text.count('import os') == 1
    assert 'import sys' in text


def test_imports_union(tmp_path):
    """Both sides rewrote the same import line: the union keeps each side's import."""
    repo = _conflicted(tmp_path, 'import os\n', 'import json\n', 'import time\n')

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    text = (repo / 'reg.py').read_text(encoding='utf-8')
    assert res['files'][0]['kinds'] == ['imports']
    assert 'import json' in text and 'import time' in text
    assert '<<<<<<<' not in text


def test_markdown_table_rows_union(tmp_path):
    """Each side appended a table row at the same spot: both rows land, header untouched."""
    base = '| Name | Value |\n|------|-------|\n| a    | 1     |\n'
    repo = _conflicted(tmp_path, base,
                       base + '| b    | 2     |\n',
                       base + '| c    | 3     |\n',
                       file='table.md')

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    text = (repo / 'table.md').read_text(encoding='utf-8')
    assert '| b    | 2     |' in text and '| c    | 3     |' in text
    assert text.count('| Name | Value |') == 1
    assert '<<<<<<<' not in text


def test_markdown_table_rows_non_additive_union(tmp_path):
    """One side edited a row, the other appended: table rows still union, deduped."""
    repo = _conflicted(tmp_path, '| a | 1 |\n',
                       '| a | 1 |\n| b | 2 |\n',
                       '| a | 9 |\n',
                       file='table.md')

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    text = (repo / 'table.md').read_text(encoding='utf-8')
    assert res['files'][0]['kinds'] == ['table-rows']
    assert '| b | 2 |' in text and '| a | 9 |' in text
    assert text.count('| a | 1 |') == 1


def test_classify_identical_and_one_sided():
    """Identical sides take one copy; a side equal to base leaves the other in charge."""
    hunk = {'line': 1, 'base': ['x\n'], 'ours': ['y\n'], 'theirs': ['y\n']}
    assert gc._classify(hunk, 'f.py') == (['y\n'], 'identical', '')
    hunk = {'line': 1, 'base': ['x\n'], 'ours': ['x\n'], 'theirs': ['y\n']}
    assert gc._classify(hunk, 'f.py') == (['y\n'], 'theirs-only', '')
    hunk = {'line': 1, 'base': ['x\n'], 'ours': ['y\n'], 'theirs': ['x\n']}
    assert gc._classify(hunk, 'f.py') == (['y\n'], 'ours-only', '')


# ————— the refusals —————

def test_semantic_conflict_stays_unresolved(tmp_path):
    """Both sides changed the same line differently: markers stay, the hunk is reported."""
    repo = _conflicted(tmp_path, 'value = 1\n', 'value = 2\n', 'value = 3\n')
    before = (repo / 'reg.py').read_text(encoding='utf-8')

    res = git_conflict_resolve(repo)

    assert not res['ok']
    assert res['resolved'] == [] and res['unresolved_hunks'] == 1
    entry = res['files'][0]
    assert not entry['resolved'] and entry['auto'] == 0
    hunk = entry['unresolved'][0]
    assert hunk['line'] >= 1 and 'both sides' in hunk['reason']
    assert 'value = 1' in hunk['base'] and 'value = 2' in hunk['ours']
    assert 'value = 3' in hunk['theirs']
    # The working file is left exactly as the cherry-pick wrote it.
    assert (repo / 'reg.py').read_text(encoding='utf-8') == before
    assert '<<<<<<<' in before


def test_union_that_broke_ast_is_restored(tmp_path):
    """Each side parses alone but the union does not: the markers come back for the file."""
    repo = _conflicted(tmp_path,
                       'if True:\n    pass\n',
                       'if True:\n    pass\nz = 0\n',
                       'if True:\n    pass\n    y = 2\n')

    res = git_conflict_resolve(repo)

    assert not res['ok']
    entry = res['files'][0]
    assert 'union broke Python syntax' in entry['note']
    assert entry['kinds'] == ['reverted'] and entry['auto'] == 0
    assert entry['unresolved'][0]['reason'].startswith('reverted:')
    text = (repo / 'reg.py').read_text(encoding='utf-8')
    assert '<<<<<<<' in text and 'z = 0' in text and 'y = 2' in text


def test_dry_run_writes_nothing(tmp_path):
    """`dry` classifies and reports but leaves every file as the conflict wrote it."""
    repo = _conflicted(tmp_path,
                       "ORDER = ('a', 'b')\n",
                       "ORDER = ('a', 'b', 'c')\n",
                       "ORDER = ('a', 'b', 'd')\n")
    before = (repo / 'reg.py').read_text(encoding='utf-8')

    res = git_conflict_resolve(repo, dry=True)

    assert res['ok'] and res['dry']
    assert res['resolved'] == []
    assert (repo / 'reg.py').read_text(encoding='utf-8') == before


def test_add_add_conflict_is_reported(tmp_path):
    """Both sides created the same file with no base: not a mechanical text conflict."""
    repo = _repo(tmp_path)
    _git(repo, 'checkout', '-qb', 'side')
    _commit(repo, 'new.py', 'x = 2\n', 'side creates')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'new.py', 'x = 1\n', 'master creates')
    _merge_conflict(repo, 'side')

    res = git_conflict_resolve(repo)

    assert not res['ok']
    assert 'add/add' in res['files'][0]['note']
    assert res['files'][0]['unresolved'][0]['reason']


def test_delete_modify_conflict_is_reported(tmp_path):
    """One side deleted the file, the other edited it: reported, never guessed."""
    repo = _repo(tmp_path, file='gone.py', text='x = 1\n')
    _git(repo, 'checkout', '-qb', 'side')
    _commit(repo, 'gone.py', 'x = 2\n', 'side edits')
    _git(repo, 'checkout', '-q', 'master')
    _git(repo, 'rm', '-q', 'gone.py')
    _git(repo, 'commit', '-qm', 'master deletes')
    _pick_conflict(repo, 'side')

    res = git_conflict_resolve(repo)

    assert not res['ok']
    assert 'delete/modify' in res['files'][0]['note']


def test_binary_conflict_is_reported(tmp_path):
    """A binary blob is not a text merge: the file is refused with a reason."""
    repo = _repo(tmp_path, file='blob.bin', text='base\n')
    _git(repo, 'checkout', '-qb', 'side')
    _write_commit(repo, 'blob.bin', b'\x00theirs\n', 'side binary')
    _git(repo, 'checkout', '-q', 'master')
    _write_commit(repo, 'blob.bin', b'\x00ours\n', 'master binary')
    _pick_conflict(repo, 'side')

    res = git_conflict_resolve(repo)

    assert not res['ok']
    assert 'binary' in res['files'][0]['note']


def test_no_conflicts_is_a_green_noop(tmp_path):
    """A repo with nothing unmerged answers ok with a note, not a failure."""
    repo = _repo(tmp_path)

    res = git_conflict_resolve(repo)

    assert res['ok'] and res['files'] == []
    assert 'no unmerged files' in res['note']


def test_not_a_repository_raises(tmp_path):
    """A directory without git stops with a clear refusal."""
    with pytest.raises(RuntimeError, match='not a git repository'):
        git_conflict_resolve(tmp_path)


# ————— merge conflicts, report, CLI —————

def test_merge_conflict_resolves_and_never_commits(tmp_path):
    """A plain merge conflict unions the same way; MERGE_HEAD stays — nothing is committed."""
    repo = _repo(tmp_path, file='reg.py', text="ORDER = ('a', 'b')\n")
    _git(repo, 'checkout', '-qb', 'side')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'd')\n", 'side entry')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, 'reg.py', "ORDER = ('a', 'b', 'c')\n", 'master entry')
    head = _git(repo, 'rev-parse', 'HEAD')
    _merge_conflict(repo, 'side')

    res = git_conflict_resolve(repo)

    assert res['ok'], git_conflict_format(res)
    assert _git(repo, 'rev-parse', '--verify', 'MERGE_HEAD')
    assert _git(repo, 'rev-parse', 'HEAD') == head
    assert _git(repo, 'ls-files', '-u')
    text = (repo / 'reg.py').read_text(encoding='utf-8')
    assert "'c'" in text and "'d'" in text


def test_format_names_the_unresolved_hunks(tmp_path):
    """The report carries the table and the base/ours/theirs excerpts of each refusal."""
    repo = _conflicted(tmp_path, 'value = 1\n', 'value = 2\n', 'value = 3\n')

    text = git_conflict_format(git_conflict_resolve(repo))

    assert 'UNRESOLVED' in text and 'reg.py' in text
    assert 'base: value = 1' in text and 'ours: value = 2' in text
    assert 'theirs: value = 3' in text


def test_main_table_and_exit_codes(tmp_path, capsys):
    """The CLI prints the table; 0 when resolved, 1 when not, 2 outside a repository."""
    repo = _conflicted(tmp_path,
                       "ORDER = ('a', 'b')\n",
                       "ORDER = ('a', 'b', 'c')\n",
                       "ORDER = ('a', 'b', 'd')\n")
    assert gc._main([str(repo), '--dry']) == 0
    out = capsys.readouterr().out
    assert 'dry run' in out and 'auto-resolved' in out
    assert gc._main([str(repo)]) == 0
    assert 'ok' in capsys.readouterr().out
    bad = _conflicted(tmp_path / 'bad', 'value = 1\n', 'value = 2\n', 'value = 3\n')
    assert gc._main([str(bad)]) == 1
    assert 'UNRESOLVED' in capsys.readouterr().out
    assert gc._main([str(tmp_path)]) == 2
    assert 'not a git repository' in capsys.readouterr().err


# ————— helpers —————

_IDENTITY = {'GIT_AUTHOR_NAME': 'Test Author', 'GIT_AUTHOR_EMAIL': 'author@example.com',
             'GIT_COMMITTER_NAME': 'Test Author', 'GIT_COMMITTER_EMAIL': 'author@example.com'}


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch):
    """Every commit, pick and merge of a test carries the test identity from the environment."""
    for key, value in _IDENTITY.items():
        monkeypatch.setenv(key, value)


def _repo(tmp_path, file='reg.py', text='x = 1\n') -> Path:
    """A synthetic repo on `master` with one base commit."""
    repo = tmp_path / 'repo'
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, 'init', '-q', '-b', 'master')
    _commit(repo, file, text, 'base')
    return repo


def _conflicted(tmp_path, base_text, ours_text, theirs_text, file='reg.py') -> Path:
    """A repo with a real cherry-pick conflict: master carries ours, the picked commit theirs."""
    repo = _repo(tmp_path, file=file, text=base_text)
    _git(repo, 'checkout', '-qb', 'side')
    _commit(repo, file, theirs_text, 'theirs')
    _git(repo, 'checkout', '-q', 'master')
    _commit(repo, file, ours_text, 'ours')
    _pick_conflict(repo, 'side')
    return repo


def _pick_conflict(repo, ref) -> None:
    """Cherry-pick that must stop in a conflict with unmerged files."""
    done = subprocess.run(['git', '-C', str(repo), 'cherry-pick', ref],
                          capture_output=True, text=True, env={**os.environ, **_IDENTITY},
                          timeout=60)
    assert done.returncode != 0, done.stdout + done.stderr
    assert 'CONFLICT' in done.stdout + done.stderr
    assert _git(repo, 'ls-files', '-u')


def _merge_conflict(repo, ref) -> None:
    """Merge that must stop in a conflict with unmerged files."""
    done = subprocess.run(['git', '-C', str(repo), 'merge', '--no-edit', ref],
                          capture_output=True, text=True, env={**os.environ, **_IDENTITY},
                          timeout=60)
    assert done.returncode != 0, done.stdout + done.stderr
    assert _git(repo, 'ls-files', '-u')


def _commit(repo, file, text, message) -> None:
    """Write one text file and commit it under the test identity."""
    (repo / file).write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _write_commit(repo, file, data, message) -> None:
    """Write raw bytes and commit them — the binary case."""
    (repo / file).write_bytes(data)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', message)


def _git(repo, *args) -> str:
    """A git call that must succeed; the test identity rides in the environment."""
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True,
                          env={**os.environ, **_IDENTITY}, timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()
