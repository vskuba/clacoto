# Code Dead — names that are defined but nobody reads

> Walks the tree, takes module-level definitions and asks whether each name occurs anywhere
> besides its own definition. Three verdicts, and only one of them means deletion.

Search: dead code candidates, defined but never called, unused function report, delete unused names

## 1. What it is for

Dead code does not stop work; it stops reading. A function whose docstring promises one
name spelling for three places looks like part of the device, and the next reader builds
a reasoning on it — yet it has no callers at all. There are hundreds of names in a
project, so this is not a job for the eye.

Usage is searched **by text across the whole repository**, not by a call graph. A call
graph would be more exact and unusable: live projects call names through `getattr` and
`setattr`, and tests substitute private names with a string (`monkeypatch.setattr`).
A graph would call exactly those names dead. The question is instead: does the name
occur anywhere besides its own definition.

## 2. Commands

```bash
PYTHONPATH=src:. python3 -m clacoto.code_.code_dead .                  # judge the tree
PYTHONPATH=src:. python3 -m clacoto.code_.code_dead . --private        # private names only
PYTHONPATH=src:. python3 -m clacoto.code_.code_dead . --only dead      # one verdict
PYTHONPATH=src:. python3 -m clacoto.code_.code_dead . --keys           # dict keys and kwargs too
```

The exit code is the number of names with the `dead` verdict. In a project the layer is
at `.clacoto/core`, so `PYTHONPATH` is `.clacoto/core`.

Real-git fixtures for these ownership checks are in `clacoto_git_test_helpers.py`.

## 3. How it works

Judge a subdirectory, search the whole repository it lies in. The root is found by `.git`
up the tree, and its existence is checked, not "is it a directory": a submodule's `.git`
is a file with a link. Searching only inside the judged folder produced dozens of false
finds whose callers lay in tests or in the entry script.

Usage is searched by text, not by a call graph. A project reaches names through `getattr`
and tests substitute private ones by a string (`monkeypatch.setattr(module, '_name', …)`):
a graph would call such names dead, though the name must match exactly there. So the
question is whether the name occurs anywhere besides its own definition.

Comments and docstrings are struck out by parsing, so a name mentioned in a comment does
not keep itself alive. Markdown and text files are not struck out at all: in markdown `#`
is a heading, and a stripper would remove the line and hide a "docs only" verdict.

Framework-called names are not dead: route handlers, fixtures, tests, `main`, `__init__`
are called by a framework or a shell, not by name. The decorator signs are compared with
`ast.unparse`, the source form, because in `ast.dump` the substring `router.` does not
exist.

In a shared layer, public names cannot be judged: the functions are called from projects.
Use `--private` there. The mode is chosen by a word, not guessed.

Three verdicts:

| Verdict | What it means | What to do |
|---------|---------------|------------|
| `dead` | occurs nowhere else | delete |
| `tests only` | the code lives for its own test | decide whether it is needed together with the test |
| `docs only` | the docs mention it, the code does not call it | doc and code diverged |

## 4. Known problems

- **These are candidates.** A name can arrive from the database, a neighbour's workflow or
  a template outside the tree. A human decides.
- **Class methods are not judged** — only module-level names. A method implementing a
  protocol is called through the base, not by name.
- **A name defined twice** (an override, a `try/except ImportError` branch) is left alone
  in definition mode: which of the two is dead is not a counter's question. In `--keys`
  mode the placements are judged together.
- **Module state** (`pool`, `logger`) is not judged; of assignments only `UPPER_CASE`
  constants are taken.
- **A syntax error is skipped silently.** The tool is auxiliary and must not fall over
  someone else's unfinished edit.
- In `deploy_precheck` the dead check is `look`, never `stop`: a deploy is not held by a
  guess. The selection is double — a name defined in a departing file, or a name mentioned
  in removed lines (the edit removed its last caller). A whole-tree sweep is a separate
  run.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e26743c6
clacoto_git_test_helpers 01572024  unverified
code_dead     9e9bf2b7
-->
