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

`--suffix` is repeatable and needs the dot. `--count` prints only the number. The optional `root`
is the directory to walk; the default is the current directory.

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
be compared.

## 5. What is skipped

`FILE_WALK_SKIP`: `.venv`, `venv`, `__pycache__`, `.git`, `node_modules`, `.idea`, `.mypy_cache`,
`.pytest_cache`, `.ruff_cache`, `dist`, `build`, and `.next`. Any other directory whose name
starts with a dot is cut too, except `.clacoto` (`FILE_WALK_DOT_KEEP`); the list is the named
part of the contract, not a "just in case" setting. A tool reading `node_modules` reports finds
in someone else's code, and people stop reading it.

## 6. Pitfalls

- A filter after the walk saves nothing; `.venv` is already enumerated. Only pruning inside
  `os.walk` avoids opening the branch.
- A branch is cut by directory name at any level, not by path. `node_modules` is skipped at the
  root and inside a package. Your own directory with such a name is also skipped; name it
  differently instead of adding an exception.
- Symlinks to directories are not expanded (`os.walk` without `followlinks`). Otherwise a shared
  docs symlink would be walked twice and proofreading would find every typo twice.
- The extension is matched with the dot. `('py',)` finds nothing; use `('.py',)`. A silent empty
  list is more honest than guessing, otherwise `--suffix .tar.gz` would work only sometimes.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0dfe4710
file_walk     12656aec  unverified
-->
