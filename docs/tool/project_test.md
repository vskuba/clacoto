# Project test — the suite with the project's interpreter and PYTHONPATH

> `project_test` runs pytest through `project_run_python`, so the suite uses the same interpreter,
> project root, and layer path as the panel. It adds target selection, `-k`/`-m` filters, the
> changed-module scope, and passes the pytest exit code through.

Search: run project tests, pytest with project interpreter, test scope for changed modules, suite in one line

## 1. What it is for

Use it instead of hand-building `cd … && .venv/bin/python -m pytest` and remembering `PYTHONPATH`.
The module is thin: `project_run_python(module='pytest', ...)` does the launch. The test runner
choices and the runtime questions are in [`../guide/project_runtime.md`](../guide/project_runtime.md).

The order is: pick the target (or `--scope` to see which suites a change touches), run, read the
pytest code.

## 2. Commands

```bash
python -m clacoto.project.project_test [target] [--k FILTER] [--m MARKER]
    [--scope] [extra pytest arguments...]
```

- `target` is a path or a pytest node (`tests/test_x.py::test_y`); the default is `tests/`.
- `--k` is the pytest `-k` filter; `--m` is the marker filter.
- `--scope` does not run anything: it shows the suites that mention the changed modules. With no
  target it takes the whole `git diff HEAD`; positional values name the modules to check.
- Extra positional arguments are passed to pytest after the filters.
- Exit code is pytest's: `0` green, `1` failures, `124` timeout, and so on.

## 3. How it works

`project_test` builds `argv = [target, '-k', ..., '-m', ..., *extra]` and calls
`project_run_python(module='pytest', argv=argv, timeout=300)`. The interpreter and `PYTHONPATH`
come from `project_python()` and `project_env()`; the working directory is the project root.

`--scope` walks the test directories whose names start with `test` and looks for the module's stem
in their files. A changed file whose stem starts with `test_` is its own target. Markers are read from `pytest.mark.<name>`
and `pytestmark`; `parametrize` is not reported as a run marker. The decision to run `llm` or
`llm_live` groups stays with a person.

## 4. Worked example

```bash
python -m clacoto.project.project_test tests/test_orders.py::test_accept -k accept -x
python -m clacoto.project.project_test tests/ --m 'not slow'
python -m clacoto.project.project_test --scope src/app/orders.py
```

The last command only lists the suites and markers; it does not run them.

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `ModuleNotFoundError` for a project module | The chosen interpreter is not the project venv, or `conftest.py` is missing. Check `python -m clacoto.project.project python` and the scaffold. |
| Exit `124` | The run hit the 300-second timeout. Pass a different timeout through `project_run` or split the suite; `124` is not a test failure. |
| `--scope` finds nothing | The module name does not appear textually in the test files, or the changed path is not in `git diff HEAD`. Pass the module path explicitly. |
| `-k` is eaten by the shell | Quote the filter, or pass it as one argument; the tool passes the list to pytest without shell quoting. |
| Tests fail only on the whole suite | A single test or `-k` filter may pass; compare the panel's line with the edit (`project_submodule state`). |
| Tests need `.env` values | The suite reads the project's environment layers; start from the project root and do not override `PYTHONPATH` by hand. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          acd092e7
project_test  439972dd
-->
