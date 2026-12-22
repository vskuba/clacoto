"""`file_walk` tests: a tree walk without the service branches — all in tmp_path.

The tree is built by hand: own files, `node_modules` at two levels, `.venv`,
`.hidden`, `build`, a symlink to a foreign folder. What is checked is exactly the branch cut
at the directory entry, not a filter after the walk, and the docstring promises:
dots are always cut, a dotted root does not count, symlinks are not expanded.
"""
import os
import subprocess
import sys
from pathlib import Path

from clacoto_tools.file_.file_walk import file_walk

REPO = Path(__file__).resolve().parents[2]


def test_file_walk_skips_service_dirs_at_every_depth(tmp_path):
    """`node_modules` is walked neither at the root nor inside a package; nor `.venv`, `.git`, `build`."""
    tree = _tree(tmp_path)
    assert file_walk(tree, ('.py',)) == [tree / 'a.py', tree / 'pkg/b.py',
                                         tree / 'pkg/sub/c.py']


def test_file_walk_no_suffixes_returns_only_regular_files(tmp_path):
    """Without an extension filter — all files except the service branches: both .md and .txt."""
    tree = _tree(tmp_path)
    found = set(file_walk(tree))
    assert {tree / 'a.py', tree / 'notes.md', tree / 'txts/d.txt'} <= found
    assert not [p for p in found if 'node_modules' in p.parts or '.venv' in p.parts
                or '.hidden' in p.parts or 'build' in p.parts
                or '__pycache__' in p.parts or '.git' in p.parts]


def test_file_walk_hidden_dirs_pruned_even_with_custom_skip(tmp_path):
    """Dotted directories are never walked — even when the custom skip is empty."""
    tree = _tree(tmp_path)
    found = set(file_walk(tree, ('.py',), skip=()))
    assert tree / 'node_modules/x.py' in found      # the list replaced — the branch was walked
    assert tree / '.hidden/p.py' not in found        # and the dot is cut even without the list


def test_file_walk_custom_skip_replaces_defaults(tmp_path):
    """A custom skip — a custom list: `build` is cut, while `venv` and `__pycache__` were walked."""
    tree = _tree(tmp_path)
    found = set(file_walk(tree, ('.py', '.pyc'), skip=('build',)))
    assert tree / 'venv/lib/r.py' in found and tree / '__pycache__/q.pyc' in found
    assert tree / 'build/out.py' not in found


def test_file_walk_hidden_files_are_included(tmp_path):
    """The dot cuts directories, not files: `.env` is in the output."""
    tree = _tree(tmp_path)
    assert tree / '.env' in set(file_walk(tree))


def test_file_walk_file_on_input_returns_itself(tmp_path):
    """A file at the input — [itself]; an extension mismatch — an empty list."""
    tree = _tree(tmp_path)
    assert file_walk(tree / 'a.py', ('.py',)) == [tree / 'a.py']
    assert file_walk(tree / 'a.py', ('.md',)) == []
    assert file_walk(tree / 'notes.md') == [tree / 'notes.md']


def test_file_walk_missing_root_is_empty(tmp_path):
    """No root — an empty list, without an exception: a walk of a foreign path stays silent."""
    assert file_walk(tmp_path / 'nowhere') == []


def test_file_walk_dot_named_root_is_walked(tmp_path):
    """The root itself with a dot — not a service branch: its content is found."""
    root = tmp_path / '.repo'
    (root / 'x.py').parent.mkdir(parents=True)
    (root / 'x.py').write_text('x', encoding='utf-8')
    assert file_walk(root, ('.py',)) == [root / 'x.py']


def test_file_walk_symlinked_dir_not_followed(tmp_path):
    """A symlink to a directory is not expanded: otherwise a shared tree would be walked twice."""
    tree = _tree(tmp_path)
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'e.py').write_text('x', encoding='utf-8')
    os.symlink(str(outside), str(tree / 'link'))
    found = set(file_walk(tree, ('.py',)))
    assert outside / 'e.py' not in found
    assert len(found) == 3


def test_file_walk_result_is_sorted(tmp_path):
    """The order is stable between runs: the output is sorted, the match is exact."""
    tree = _tree(tmp_path)
    found = file_walk(tree, ('.md', '.txt'))
    assert found == sorted(found) == [tree / 'notes.md', tree / 'txts/d.txt']


def test_file_walk_prune_cuts_branch_by_predicate(tmp_path):
    """`prune` cuts a branch by a predicate on the path — where the name in `skip` has nothing to do with it."""
    tree = _tree(tmp_path)
    found = file_walk(tree, ('.py',), prune=lambda p: p.name == 'sub')
    assert found == [tree / 'a.py', tree / 'pkg/b.py']       # `sub` with its c.py was not walked


def test_file_walk_prune_never_sees_the_root(tmp_path):
    """The walk root is not shown to the predicate and not cut: it is always walked."""
    tree = _tree(tmp_path)
    seen = []
    found = file_walk(tree, ('.py',), prune=lambda p: seen.append(p) or True)
    assert tree / 'a.py' in found and tree not in seen       # the top level is intact
    assert tree / 'pkg' not in found                        # the branches below were cut
    assert seen and all(p != tree for p in seen)


def test_file_walk_cli_counts_without_service_dirs(tmp_path):
    """The CLI smoke: `--count` counts only own files, exits zero."""
    tree = _tree(tmp_path)
    proc = subprocess.run(
        [sys.executable, '-m', 'clacoto_tools.file_.file_walk', str(tree), '--suffix', '.py', '--count'],
        cwd=REPO, env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == '3'


def _tree(tmp_path):
    """A tree of the shape: a.py, notes.md, pkg/{b.py, sub/c.py} plus service branches."""
    tree = tmp_path / 'tree'
    files = {'a.py': 'x', 'notes.md': 'x', 'pkg/b.py': 'x', 'pkg/sub/c.py': 'x',
             'txts/d.txt': 'x', 'node_modules/x.py': 'x', 'pkg/node_modules/y.py': 'x',
             '.venv/lib/z.py': 'x', '.git/hooks/h.py': 'x', '.hidden/p.py': 'x',
             'build/out.py': 'x', 'venv/lib/r.py': 'x', '__pycache__/q.pyc': 'x',
             '.env': 'SECRET=1'}
    for name in files:
        p = tree / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(files[name], encoding='utf-8')
    return tree