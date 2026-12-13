# A project's suite in one line: the same interpreter as the panel's

> To run a suite by hand (`cd`, `pytest -k`, a wrong `.venv`) means catching
> failures of "launched in the wrong place": a pytest without the common layer's PYTHONPATH breaks at
> the first import. `project_test()` — exactly `project_run_python(module='pytest',
> ...)`: a project's interpreter, a project's root, a PYTHONPATH with the common layer; plus
> a target, `-k`/`-m` and an exit code. The tool —
> `.clacoto/core/tools/dev/project_/project_test.py`,
> CLI: `python3 -m project_.project_test tests/ --k <filter>`.

## 1. A run is not about arguments, but about the launch environment

All the magic — not in assembling an argv, but in with what and from where pytest is launched:
`project_python()` (a project's virtual environment) and `project_env()` (a PYTHONPATH of
the root and the common layer). A system python with the same argv — that is already a different launch:
it knows neither the project nor its dependencies. Therefore a module is thin: everything
is done by `project_run_python` (see `project_runtime.md`), here only a target,
filters and an exit code.

## 2. Where to look when it is red

A suite walks into a **running** panel (see `uvicorn_dev.md`): before blaming
a test, compare a panel's line with the edit — `project_submodule_state()`. A run of a piece of a suite — `project_test('tests/test_x.py::test_y')`; a green piece with
everything red — that is already a question of `-k`, not of the layer.

## Rakes

- **`124` — not a test's failure, but a run's timeout**: `project_run_python` gives
  it when a process is removed on a `timeout`; it is worth telling apart from pytest's code (1) before
  reading logs.
- **A `-k` without quotes is eaten by the shell**: arguments ride off as a list — a
  shell does not quote them, in compound commands one forgets this by hand.