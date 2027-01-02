# `tests_connect` — connect a Python project to the test sandbox

> One command gives a Python project an isolated test run: a guarded block in its root
> conftest, the package in its development dependencies, and `--check` proving a plain
> `pytest` entered the sandbox.

Search: tests_connect, connect test sandbox, one command sandbox connection, tests_connect plan apply check

## 1. Purpose

A project that never heard of Clacoto gets the shared test sandbox without learning its
parts: the isolation plugin switches on only when the package is importable, so a
machine without it runs the tests exactly as before.

## 2. Commands

```bash
python -m clacoto_tools.tests_.tests_connect [ROOT]            # plan, nothing changes
python -m clacoto_tools.tests_.tests_connect --apply           # connect it
python -m clacoto_tools.tests_.tests_connect --check           # prove it
python -m clacoto_tools.tests_.tests_connect --python PATH     # use this interpreter
```

## 3. How it works

`tests_connect(root, check=False, apply=False)` finds the interpreter the project uses
(`.venv`, `venv`, `app/.venv`, or `--python`), the conftest pytest takes as its rootdir,
and the home of its development dependencies (`requirements-dev.txt`,
`requirements-test.txt`, or a `dev`/`test` group of `pyproject.toml`). `--apply` adds
the marked block, the dependency and the install; `--check` runs one throwaway test
through the project interpreter and prints one line per fact. A dirty file is refused
with its name; a second `--apply` changes nothing.

## 4. What breaks at the first connection

The break table (`tests_connect_break_table`) names what you see, why, and what to do —
real home file, network, real database, real browser, fixed port — with only markers
that exist. The missing markers (`tests_connect_missing_markers`) are `clacoto_network`,
`clacoto_db`, `clacoto_browser` and `clacoto_port`; the guard or setting in the table
is the way in until they are registered.

## 5. Known problems

- `--check` inside a sandbox already keeps the marker and its read-only launch home as
  the stand-in real home, so it never nests bubblewrap on bubblewrap.
- A project interpreter without `pip` reports the install as not done; the block and
  the dependency still land, and `--check` names the missing install.
- The version added is the one `importlib.metadata` reports for `clacoto-tools` in the
  project interpreter; a checkout import without metadata falls back to
  `clacoto_tools.__version__`.

## 6. See also

The guide [`connect_test_sandbox`](../guide/connect_test_sandbox.md) carries the whole
job for a person, including undo; the sandbox shape itself is on the
[`tests_sandbox` page](tests_sandbox.md) and the isolation plugin on the
[`tests_isolation` page](tests_isolation.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9f2cf19e
tests_connect 9dd5cb44
-->
