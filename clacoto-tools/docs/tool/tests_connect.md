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
python -m clacoto_tools.tests_.tests_connect --rev COMMIT      # pin both packages to this commit
```

## 3. How it works

`tests_connect(root, check=False, apply=False)` finds the interpreter the project uses
(`.venv`, `venv`, `app/.venv`, or `--python`), the conftest pytest takes as its rootdir,
and the home of its development dependencies (`requirements-dev.txt`,
`requirements-test.txt`, a `dev`/`test` group of `pyproject.toml`, or a PEP 735
`[dependency-groups]` `dev`/`test`). `--apply` adds the marked block, the two git
dependency lines and the install; `--check` runs one throwaway test through the project
interpreter and prints one line per fact. A dirty file is refused with its name; a
second `--apply` changes nothing.

Neither package is on PyPI: the pin is a commit of the one repository that holds both,
read from the installed distribution's `direct_url.json` (an editable install counts
only when its HEAD is contained in `origin/master`), or from `--rev`. The two lines are
`clacoto @ git+https://github.com/vskuba/clacoto@<commit>` and
`clacoto-tools[tools] @ git+https://github.com/vskuba/clacoto@<commit>#subdirectory=clacoto-tools`.
All refusals (dirty files, Python older than 3.10, unknown commit, no installer) come
first, then the install by `pip` or `uv pip --python`, then the two files. `--check`
reads a `tests.run` event from a core journal pointed at the scratch folder, so the
recorded fact holds only when the project's own interpreter carries the core.

## 4. What breaks at the first connection

The break table (`tests_connect_break_table`) names what you see, why, and what to do —
real home file, network, real database, real browser, fixed port — with only markers
that exist. The missing markers (`tests_connect_missing_markers`) are `clacoto_network`,
`clacoto_db`, `clacoto_browser` and `clacoto_port`; the guard or setting in the table
is the way in until they are registered.

## 5. Known problems

- `--check` inside a sandbox already keeps the marker and its read-only launch home as
  the stand-in real home, so it never nests bubblewrap on bubblewrap.
- A project interpreter without `pip` installs through `uv pip --python`; with neither
  `pip` nor `uv` the apply is refused before anything is written.
- An editable install pins only when its HEAD is contained in `origin/master` of that
  checkout; a newer local HEAD waits for a push, or takes `--rev`.

## 6. See also

The guide [`connect_test_sandbox`](../guide/connect_test_sandbox.md) carries the whole
job for a person, including undo; the sandbox shape itself is on the
[`tests_sandbox` page](tests_sandbox.md) and the isolation plugin on the
[`tests_isolation` page](tests_isolation.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4d82af88
tests_connect 11d8f9cb
-->
