# Code Import — dead imports and the prefix codemod

> `code_import` reports imports that nobody in the same file reads. `code_import_prefix`
> rewrites imports of chosen packages to a new prefix, by source spans, dry-run by default.

Search: unused imports in a file, dead import wires, rewrite imports to a package prefix, move packages under a namespace

## 1. What it is for

A dead import promises a dependency the file does not have: the next reader judges by the
first line what the module lives on. `code_import` checks an import **inside its own
file** — is the name read at least once. `code_dead` judges definitions across the whole
repository; the two roads do not merge, because the verdicts have different grounds and
different costs of a false trigger.

`code_import_prefix` is the move codemod. When packages move under a namespace, every
consumer of the old short name (`from mysql_.mysql_ import ...`) must start saying
`from clacoto_tools.mysql_.mysql_ import ...`. It rewrites `.py` imports and dotted string
literals (patch targets, `import_module` names, `python -m` arguments in strings);
docstrings are prose and stay.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_import src                 # a file or a tree
PYTHONPATH=src:. python3 -m clacoto.code_.code_import . ; echo $?        # exit — candidates

PYTHONPATH=src:. python3 -m clacoto.code_.code_import_prefix src hooks scripts --names-dir src/clacoto
PYTHONPATH=src:. python3 -m clacoto.code_.code_import_prefix . --names mysql_,jira_ --prefix clacoto --apply
```

`code_import` exits with the number of candidates. `code_import_prefix` is a dry-run unless
`--apply` is passed; `--modules` selects dotted module addresses for packages the project
owns too (only those modules move); `--exclude` skips path globs; `--no-strings` leaves
dotted string literals alone; `--prefix` defaults to `clacoto`; `--rename old=new,...` renames
components inside `clacoto.*` names.

## 3. How it works

`code_import` parses one file, collects the read names and keeps the imports whose name is
not among them. Read counts as: any `ast.Name` in Load context (`json.dumps` reads `json`, while
`json = None` does not), a name in `__all__` (a deliberate re-export), and both branches of
`try: import x / except ImportError: x = None` (the name as a whole is judged, not the
import line). It deliberately leaves out `__init__.py`, `from __future__`, `import *` and
an import line marked `# noqa`.

`code_import_prefix` rewrites by source spans, not by `ast.unparse`, so comments,
formatting and quote styles survive; only the named tokens change. Usages are judged by
scope: a function-local `state` next to `import state.state` keeps its own usages, while
module-level ones gain the prefix. Relative imports are left alone — they already follow
their package.

## 4. Known problems

- **A name built by a string is invisible**: `getattr(mod, 'x')`,
  `importlib.import_module`, framework registries. The report is a list of candidates; a
  human or a suite guard decides, and a known place carries `# noqa`.
- **The judgment is the whole file.** A name imported only for a neighbour through
  `from module import name` is legitimately dead here and lives in that neighbour —
  `code_dead` should call it, not this tool.
- **`skip` in `file_walk` replaces the standard list**, not adds to it. Append to
  `FILE_WALK_SKIP`; do not overwrite it.
- **A file that fails to parse is skipped without a message** — this helper must survive an
  unfinished edit.
- `code_import_prefix` reports what it cannot rewrite safely instead of guessing: a name
  rebound at module level, an f-string holding a dotted name, a dotted string with a
  non-name tail (`'X.y:attr'`), a file that does not parse, a mixed
  `from jira_ import jira_api, jira_branches`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6071a62d
code_import   56b5a8f2
code_import_prefix a7191f4c
-->
