"""Tree files without the service branches: a walk that does not enter `.venv`.

Search: tree files without service branches, walk that does not enter venv git node modules, source files of the whole repository
Documentation: file_walk

Four tools at once need a walk over a repository for sources — the inventories
(`tool_catalog`), the proofreading (`tool_typo`), the name search by layers (`code_impact`),
the layout check (`page_wire`), — and all four wrote this the same way:
`rglob('*')` with a list of service folders in the filter AFTER the walk. A filter after
the walk saves nothing: the whole virtual-env tree is walked and only then
thrown away.

The numbers of this repository: `rglob('*.py')` gives 22,237 paths for 204 of its own —
0.31 s; the same walk with the branches cut at the directory entry — 0.001 s. Three hundred
times. On `rglob('*')` (how `code_impact` searches) the difference is even rougher: 78,722 paths
against 280.

Hence one function instead of four copies: the list of service branches and the walk order
are named once, and the caller says only which extensions it needs.
"""
import argparse
import os

from pathlib import Path
from typing import NamedTuple

# The branches never entered: other people's code, caches, the service stuff. Cut
# DURING the walk (`dirs[:]`), not by a filter after it — that is the whole saving.
# Any dotted folder is a service one by convention (`.claude/worktrees` — someone else's
# checkouts, and in an inventory they give duplicates of the same library), so the list
# below is only a reminder: the cut is by the `.` sign at the start of the name, not by the list.
FILE_WALK_SKIP = ('.venv', 'venv', '__pycache__', '.git', 'node_modules',
                  '.idea', '.mypy_cache', '.pytest_cache', '.ruff_cache',
                  'dist', 'build', '.next')

# The dot that is not «junk»: `.clacoto/` — the working directory of the project tools,
# it is walked by both find and the inventory, and by pytest. Any dot is cut, except the named one.
FILE_WALK_DOT_KEEP = ('.clacoto',)


class FileWalkDefaults(NamedTuple):
    """The walk defaults as one value: the branches never entered and the dot folder that is kept.

    Search: file walk defaults skip and dot keep, one value of the walk branches

    The two constants keep their names for the layer and for the tests; this record is the public
    face of the same two names — a consumer reads the defaults through it and never owns the
    private constants.
    """
    skip: tuple
    dot_keep: tuple


def file_walk_defaults() -> FileWalkDefaults:
    """The walk defaults: the branches never entered and the dot folder that is kept.

    Search: get the file walk defaults, the skip list and the dot keep of a tree walk

    A consumer that wants the defaults without owning them calls this and passes the values on;
    `FILE_WALK_SKIP` and `FILE_WALK_DOT_KEEP` stay the single source it reads from.
    """
    return FileWalkDefaults(skip=FILE_WALK_SKIP, dot_keep=FILE_WALK_DOT_KEEP)


def file_walk(root='.', suffixes=(), skip=FILE_WALK_SKIP, prune=None) -> list:
    """Tree files, bypassing `.venv`, `.git`, `node_modules` and the rest of the service stuff.

    Search: walk project files skipping venv, tree sources bypassing service dirs, which files belong to the code

    Args:
        root: the walk root; a file at the input is returned as itself (a single
            element) — the caller needs no branch «what if this is a file».
        suffixes: extensions with a dot (`('.py',)`, `('.py', '.md')`);
            empty — all files.
        skip: the branch names not to enter; by default
            `FILE_WALK_SKIP` and `FILE_WALK_DOT_KEEP`. Dotted directories are never walked —
            with this list and with a custom one.
        prune: a `path -> bool` predicate on every subdirectory before entry:
            True — the branch is cut. Names for the whole tree (`skip`) cannot be expressed
            by it, and there are rules not about the name: a foreign project directory
            is cut by a sign inside it. The walk root itself is not shown to the predicate
            — it is always walked.

    Returns:
        list[Path]: the sorted list of paths from `root` — the order is
        stable between runs, one can compare the outputs on it.

    ⚠ A branch is cut **by the directory name at any level**, not by the path:
    `node_modules` will not be walked either at the root or inside a package. The flip
    side — your own directory with such a name will not be walked either; name it
    otherwise, rather than widen `skip` with an exception. The same law — for dots:
    directories with `.` at the start of the name are never walked (`.claude/worktrees`
    — someone else's checkouts of the same library), the walk root itself does not count.
    Rules not about the name — their place is in `prune`; the order of the cuts: first `skip`
    and dots, then `prune`.

    ⚠ Symlinks to directories are not expanded (`os.walk` without `followlinks`):
    `docs-common -> ../clacoto/docs` would otherwise be walked twice.
    """
    base = Path(root)
    if base.is_file():
        return [base] if not suffixes or base.suffix in suffixes else []

    skip = set(skip)
    found = []
    for folder, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in skip
                   and (d in FILE_WALK_DOT_KEEP or not d.startswith('.'))
                   and not (prune and prune(Path(folder) / d))]
        for name in files:
            if not suffixes or os.path.splitext(name)[1] in suffixes:
                found.append(Path(folder) / name)
    return sorted(found)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Tree files without the service branches (.venv, .git, '
                    'node_modules): what a tool would walk at all.')
    ap.add_argument('root', nargs='?', default='.', help='the walk root')
    ap.add_argument('--suffix', action='append', default=[], metavar='.py',
                    help='an extension with a dot, repeatable; empty — all files')
    ap.add_argument('--count', action='store_true', help='only the number')
    ns = ap.parse_args()
    paths = file_walk(ns.root, tuple(ns.suffix))
    print(len(paths) if ns.count else '\n'.join(str(p) for p in paths))