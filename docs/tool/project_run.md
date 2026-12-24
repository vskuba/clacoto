# Project run — one-off code with the project's interpreter and environment

> `project_run` starts a program from the project root with the project interpreter and
> `PYTHONPATH`; `project` answers which root, interpreter, and environment; `project_run_artifact`
> saves a trace of an outward run. Use them in this order: ask `project`, run with `project_run`,
> keep the trace.

Search: run one-off python in project, project interpreter and pythonpath, run script or module with project env, save run trace, timeout exit 124

## 1. What it is for

| Module | Job |
|--------|-----|
| `project` | `root`, `main-root`, `python`, `env`: the environment questions |
| `project_run` | run code, a file, or a module in that environment |
| `project_run_artifact` | save one outward run as a timestamped file that is never overwritten |

The runtime questions and the container alternatives are in
[`../guide/project_runtime.md`](../guide/project_runtime.md). This page is the command order and
the traps of the three modules.

## 2. Commands

```bash
python -m clacoto.project.project root|main-root|python|env [--only PREFIX,...]
python -m clacoto.project.project_run -c '<code>'
python -m clacoto.project.project_run -a '<coroutine body>'
python -m clacoto.project.project_run -m <module> [args...]
python -m clacoto.project.project_run <file> [args...]
python -m clacoto.project.project_run - < file
python -m clacoto.project.project_run ... [--timeout SECONDS] [--strip NAME[,PREFIX*]]
```

- `project root` is the checkout root; `main-root` is the main checkout (a worktree shares it);
  `python` is the chosen interpreter; `env` prints `PYTHONPATH=...`, or with `--only` the selected
  variables from the config layers.
- `project_run` accepts exactly one source: `-c`, `-a`, `-m`, a file, or `-` for standard input.
  `-a` wraps the body into a coroutine and calls `asyncio.run` itself.
- The CLI timeout defaults to 300 seconds; `0` means no limit. A killed run exits `124`.
- `--strip` removes inherited variables from the child; a trailing `*` removes a whole prefix.
- `project_run_save(payload, cmd='run', runs_dir='')` has no CLI. It writes a `0600` file under a
  `0700` directory, never overwrites (`O_EXCL`), and returns the path. With no `runs_dir` the file
  goes to `~/.cache/<project>/runs`.

## 3. How it works

`project_python()` returns the running interpreter first when the layer is installed in the
project's own environment; otherwise it chooses the active environment (`VIRTUAL_ENV`), then
`.venv` or `venv` at the project root, then the main checkout's `.venv`, then the current
interpreter. The last step is an honest fallback, not a working one: project dependencies usually
are not there.

`project_env()` builds the child environment with the project root and, unless the layer is a
pip-installed package, the layer on `PYTHONPATH`; the inherited `PYTHONPATH` is appended at the
tail, so the project's paths win. The child starts
at the project root. The output is not captured: a long script is visible while it runs.

`project_run_artifact` is the single place that names run files: `project_run_dir()` is the default
folder, `project_run_save` adds `saved_at` to a dict payload when it is absent and serializes datetimes. The file name
carries a sanitized command signature and a timestamp.

## 4. Worked example

Ask the environment, then run the same piece of code and save the answer:

```bash
python -m clacoto.project.project python
python -m clacoto.project.project_run -c 'import sys; print(sys.executable)'
python -m clacoto.project.project_run -a 'from app.health import check; print(await check())'
```

From Python, the same run is:

```python
from clacoto.project.project_run import project_run_python
from clacoto.project.project_run_artifact import project_run_save

rc = project_run_python(module='pytest', argv=['tests/test_health.py', '-q'])
project_run_save({'rc': rc}, cmd='pytest-health')
```

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `ModuleNotFoundError` for a project package | The chosen interpreter is the current fallback, not `.venv`. Run `project python`; create the venv or set `VIRTUAL_ENV`. |
| The child sees a stale variable | It arrived from the parent environment; remove it with `--strip NAME` or `--strip PREFIX*`. |
| Exit `124` | The run hit the timeout. Raise `--timeout` or pass `0` for no limit; it is not the program's own failure code. |
| A relative file path is not found | The child starts at the project root, not at the caller's directory. |
| `project_run_save` keeps creating new files | That is the contract: every outward run is its own timestamped file, never an overwrite. |
| A script works in the shell but not here | The shell had `PYTHONPATH` or an activated venv; `project_run` builds both from the project. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          e63cd916
project       964f2005
project_run   7e5497d6
project_run_artifact 558c4cf0
-->
