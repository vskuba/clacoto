# File Walk — walking the tree without service branches

> Many tools at once need to walk a repository for sources, and everyone wrote it
> identically: `rglob('*')` with a list of service folders in a filter **after** the walk.
> A filter after the walk saves nothing — the `.venv` tree is enumerated entirely and then thrown away.
> `file_walk` prunes the branch **on entry** into the directory: the same files, hundreds of times cheaper.

## 1. Why this is a separate function

There were four copies — `tool_catalog`, `tool_typo` (three walks), `code_impact`, `page_wire` —
and each carried its own list of service folders. Such lists drift silently: a tool
unaware of `.mypy_cache` one day starts reading someone else's cache and reporting finds
in it.

This repository's numbers (204 of our own `*.py`, `.venv` at 65 thousand files):

| How they searched | Paths enumerated | Time |
|------------|-----------------|-------|
| `rglob('*.py')` + filter after | 22,237 | 0.310 s |
| `rglob('*')` + filter after (this is how `code_impact` searched) | 78,722 | ~0.9 s |
| `file_walk` with branch pruning | 204 | 0.001 s |

From this `tool_find` 0.60 → 0.30 s, `tool_typo` 0.81 → 0.52 s, `code_impact` 0.79 → 0.28 s.
The numbers — with a cold interpreter start; the walk itself is ~43 times faster.

## 2. How to call

```python
from file_.file_walk import file_walk

file_walk('.', ('.py',))                  # the repository's sources
file_walk(root, ('.py', '.md'))           # code and prose at once
file_walk('clacoto_tools/image_/image_.py', ('.py',))   # a file on input — it on output
```

```bash
PYTHONPATH=. python3 -m clacoto_tools.file_.file_walk --suffix .py --count   # what the tool would walk at all
PYTHONPATH=. python3 -m clacoto_tools.file_.file_walk docs --suffix .md      # the file list
```

Returned is a **sorted** list of `Path` — the order is stable between runs, you can
compare two runs' outputs on it.

## 3. What is skipped

`FILE_WALK_SKIP`: `.venv`, `venv`, `__pycache__`, `.git`, `node_modules`, `.idea`,
`.mypy_cache`, `.pytest_cache`, `.ruff_cache`, `dist`, `build`, `.next`.

The list is part of the contract, not a "just in case" setting: a tool reading
`node_modules` reports finds in someone else's code, and people stop reading it.

## Rakes

1. **A filter after the walk saves nothing** — `.venv` is already enumerated. What saves is only
   `dirs[:] = [...]` inside `os.walk`: the branch is never opened.
2. **A branch is cut by directory name at any level, not by path** — `node_modules` will not
   be walked either at the root or inside a package. The flip side: your own directory with such a name
   also will not be walked. Name it differently, do not extend `skip` with an exception.
3. **Symlinks to directories are not expanded** (`os.walk` without `followlinks`). Otherwise
   `.claude/docs-common -> ../clacoto/docs` would be walked twice, and proofreading would find
   every typo twice.
4. **The extension is matched with the dot** — `('py',)` finds nothing, you need `('.py',)`.
   A silent empty list is more honest here than a guess: otherwise `--suffix .tar.gz` would work
   every other time.