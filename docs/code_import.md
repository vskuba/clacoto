# Tool import — imports that nobody in the file reads

> `src/clacoto/code_/code_import.py`: the whole file on AST — each import's name and the question,
> did it occur even once more in this same file. Not definitions (`code_dead` answers for
> those), but wires: promises of dependencies that nobody pulled.

    PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_import src
    PYTHONPATH=.clacoto/core python3 -m clacoto.code_.code_import . ; echo $?   # the guard

The exit code — the number of candidates.

## 1. Why

A dead import lied to a reader twice in one session: `import random` in a file
where a neighbor's lottery removed the share of calls, and `site_setting` in a module
that stopped reading settings after the share moved into the `dice` step. Both were found
by hand and by accident, alongside other work; the working images have no linters.

The difference from `code_dead` is fundamental, and merging them spoils both: that one judges
definitions **across the whole repository** (a name has as many callers as the
addresses it remembered), while an import is checked **inside its own file** — it is not
a definition, but an obligation to this same file. The verdicts have different
grounds and a different price of a false positive.

## 2. The device

The order for one file: parse the tree → collect the read names → write out
the imports → keep those whose name is not in the read ones.

Read counts as:

- any occurrence of `ast.Name` — `json.dumps` reads `json`, a decorator reads
  the decorated, an f-string line reads the names inside `{}`;
- a name in `__all__` — a re-export as deliberate use;
- both branches of `try: import x / except ImportError: x = None` — the name occurs,
  both are alive, otherwise — both are dead; it is exactly the name that is judged, not the import line.

Deliberately outside the judgment:

| What | Why |
|-----|--------|
| `__init__.py` | re-export is a package idiom, another file reads it |
| `from __future__` | is obliged to be silent, gives no name |
| `import *` | names no names, nothing to judge |
| `# noqa` on an import line | the standard loophole for an import for a side effect |

## Pitfalls

⚠ **A name built by a string is invisible**: `getattr(mod, 'x')`,
`importlib.import_module`, framework registries. The report is a list of candidates:
a human or a suite guard decides, not this module; for known places —
`# noqa`.

⚠ **The judgment is the whole file**, a name from another file is not needed here at all: an import
needed only by a neighboring module via `from module import name` is legitimately dead at
ours and lives in that neighbor — `code_dead` should call it, not this one.

⚠ **`skip` in `file_walk` replaces the standard list, not adds to it**: the first
version passed its own three names and spent forty seconds studying `site-packages` instead
of the project's tree. We append to `FILE_WALK_SKIP`, not overwrite.

⚠ **A syntax error in a file — a silent skip**: the tool is auxiliary
and must not fall because of someone else's unfinished unfinished edit; nobody will see the broken file,
but the report also will not be lost under a stack of exceptions.