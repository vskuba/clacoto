# File Walk — walking the tree without service branches

> Walk a directory for selected suffixes and prune service folders on entry, so the same files are returned hundreds of times cheaper.

Search: walk repository sources, skip venv and node_modules, file tree without service branches, recursive file list by suffix, prune directory on entry

## 1. What it is for

Many tools walk a repository for sources, and each wrote `rglob('*')` with a list of service
folders in a filter after the walk. A filter after the walk saves nothing: the `.venv` tree is
enumerated entirely and then thrown away. `file_walk` prunes the branch on entry into the
directory, returning the same files much cheaper.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_walk --suffix .py --count
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_walk docs --suffix .md
PYTHONPATH=clacoto-tools python -m clacoto_tools.file_.file_walk . --suffix .py --suffix .md
```

`--suffix` is repeatable and needs the dot; with no suffix, every file is returned. `--count`
prints only the number. The optional `root` is the directory to walk; the default is the current
directory.

## 3. Why this is a separate function

There were four copies in different tools, each carrying its own list of service folders. Such
lists drift silently: a tool unaware of `.mypy_cache` starts reading someone else's cache and
reporting finds in it. One walk keeps the skip list in one place.

A walk over the repository root with a post-filter enumerates the whole virtual environment
before discarding it; `file_walk` cuts those branches at the directory entry and returns only
the sources. The difference grows with the size of the service folders.

## 4. How to call

```python
from clacoto_tools.file_.file_walk import file_walk

file_walk('.', ('.py',))                  # the repository's sources
file_walk(root, ('.py', '.md'))           # code and prose at once
file_walk('clacoto_tools/image_/image_.py', ('.py',))   # a file on input is returned as is
```

The return is a sorted list of `Path`; the order is stable between runs, so two runs' outputs can
be compared. `prune` is an optional `path -> bool` predicate called on every subdirectory before
entry; `True` cuts the branch. The walk root is never passed to `prune`; the name and dot cuts run
first. `file_walk_defaults()` returns the default skip and dot-keep tuples as a `FileWalkDefaults`
record.

## 5. What is skipped

`FILE_WALK_SKIP`: `.venv`, `venv`, `__pycache__`, `.git`, `node_modules`, `.idea`, `.mypy_cache`,
`.pytest_cache`, `.ruff_cache`, `dist`, `build`, and `.next`. Any other directory whose name
starts with a dot is cut too, except `.clacoto` (`FILE_WALK_DOT_KEEP`); the list is the named
part of the contract, not a "just in case" setting. A tool reading `node_modules` reports finds
in someone else's code, and people stop reading it. The walk root itself is always walked, even
if its name is in the skip list or starts with a dot.

## 6. Pitfalls

- A filter after the walk saves nothing; `.venv` is already enumerated. Only pruning inside
  `os.walk` avoids opening the branch.
- The `skip` and dot cuts are by directory name at any level, not by path. `node_modules` is
  skipped at the root and inside a package. Your own directory with such a name is also skipped;
  name it differently instead of adding an exception. `prune` is the path-based escape.
- Symlinked subdirectories are not expanded (`os.walk` without `followlinks`). Otherwise a shared
  docs symlink would be walked twice and proofreading would find every typo twice.
- The extension is matched with the dot. `('py',)` finds nothing; use `('.py',)`. A silent empty
  list is more honest than guessing, and only the last extension is compared, so
  `--suffix .tar.gz` never matches.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          adb6d628
file_walk     12656aec
-->
