# The project's suite in one line: the same interpreter as the panel's

> Running the suite by hand (`cd`, `pytest -k`, the wrong `.venv`) means catching
> failures of "ran it in the wrong place": pytest without the common layer's PYTHONPATH breaks on the
> first import. `project_test()` — exactly `project_run_python(module='pytest',
> ...)`: the project's interpreter, the project's root, PYTHONPATH with the common layer; plus
> the target, `-k`/`-m` and the exit code. The tool —
> `.clacoto/core/src/clacoto/project/project_test.py`,
> CLI: `python3 -m clacoto.project.project_test tests/ --k <filter>`.

## 1. The run is not about the arguments, it is about the launch environment

The whole magic is not in assembling argv, but in what and from where pytest is launched:
`project_python()` (the project's virtual environment) and `project_env()` (the PYTHONPATH
of the root and the common layer). A system python with the same argv — this is already another run:
it knows neither the project, nor its dependencies. So the module is thin: everything
is done by `project_run_python` (see `guide/project_runtime.md`), here only the target,
the filters and the exit code.

## 2. Where to look when it is red

The suite goes to the **running** panel (see `clacoto-tools/docs/tool/uvicorn_dev.md`): before blaming the
test, compare the panel's line with the edit — `project_submodule_state()`. A run
of a piece of the suite — `project_test('tests/test_x.py::test_y')`; a green piece with
the whole red — this is already a question of `-k`, not of the layer.

## Pitfalls

- **`124` is not a test failure, it is a run timeout**: `project_run_python` gives
  it when the process is killed by `timeout`; telling it apart from a pytest code (1) is worth doing before
  reading the logs.
- **`-k` without quotes is eaten by the shell**: the arguments arrive as a list — they are not
  quoted by the shell; by hand in compound commands this is forgotten.
