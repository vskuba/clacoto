# Project runtime — what to run code with in a project

> A one-off action in someone else's project stumbles not on the code, but on the environment:
> where the root is, which interpreter, what is in `PYTHONPATH`. The ordinary answer — a long
> compound command `cd … && .venv/bin/python - <<'EOF'` — is fragile, loses the exit code and
> hides the real interpreter. The `project` and `project_run` tools answer these questions
> once, and a one-off run after that is one short command.

Search: run code in project environment, project python interpreter, project root and main root, one-off python command, project env PYTHONPATH

## 1. Before you start: the environment questions

| Question | Answers | Why a hand-made answer is bad |
|---|---|---|
| where the project root is | `config_root_project_root()` | the process's working directory is not the root: the agent's role starts in the deployment |
| where the root of the **main** deployment is | `config_root_main_root()` | external systems remember the project by directory, and from the deployment that directory is different |
| with which interpreter | `project_python()` | the system Python does not see the project's dependencies, the import falls |
| what is in `PYTHONPATH` | `project_env()` | without the shared layer nothing from it is imported |
| how to run code | `project_run_python()` | the heredoc breaks on quotes, has no timeout and swallows the exit code |

The dependency between them is one-way: `project_run` asks the directory of `project`; there
is no feedback. So `project` works where there is no database at all.

Check the environment before writing the code:

```bash
python <shared layer>/src/clacoto/project/project.py root       # the project root
python <shared layer>/src/clacoto/project/project.py main-root  # the main deployment root
python <shared layer>/src/clacoto/project/project.py python     # what to run with
python <shared layer>/src/clacoto/project/project.py env        # variables for a child process
```

The first two commands need neither dependencies nor settings — only the standard library;
they always answer, even in an empty environment. `root` matched the working directory — an
ordinary copy; differs — a deployment (worktree), and further it matters which of the two
roots to ask.

The root is computed **from the position of the file itself**, not from the working directory
and not from git: the module lies in the shared layer inside the project, and the number of
steps to the root from it is always the same. So the answer does not depend on where the
process was started from. The two roots differ only in a deployment, and the difference is
not cosmetic: everything that remembers the project **by directory** (the container
orchestrator first of all) knows only the main one. The rule is simple: yours — from
`config_root_project_root()`, someone else's — from `config_root_main_root()`. The old names
`clacoto.project.project_root` and `project_main_root` still answer as aliases
([../reference/alias_registry.md](../reference/alias_registry.md)).

## 2. Run code — choose by the task

| Task | With what | Why |
|---|---|---|
| an expression in one or two lines | `project_run.py -c '…'` | no file and no temporary paths |
| the same, but with `await` | `project_run.py -a '…'` | the `asyncio.run` wrapper is appended itself |
| a finished file | `project_run.py <file> [args]` | the same interpreter and path as the project's |
| a module or tests | `project_run.py -m <module> [args]` | the module's entry point in the project's environment |
| long code | `project_run.py -` | the text from the standard input: the shell's quotes do not participate |
| a run from your own code | `project_run_python(...)` | returns the exit code, not the text |

```bash
python <shared layer>/src/clacoto/project/project_run.py -c 'print(1)'
python <shared layer>/src/clacoto/project/project_run.py -a 'print(await coro())'
python <shared layer>/src/clacoto/project/project_run.py -m <module> -- --module-flag
echo 'print(1)' | python <shared layer>/src/clacoto/project/project_run.py -
```

The timeout is on **by default**, not by request: a one-off run that hung would otherwise hold
the caller forever. The default is 300 s; `-t 0` removes the limit. The process killed by
timeout gives code `124` — the same as the system utility `timeout`, so the caller does not
have to remember a special number. `--strip` drops inherited environment variables (or
`PREFIX*` prefixes) before the child starts, so the agent's own `MYSQL_*` cannot beat the
project's `.env`.

The output is not intercepted: the child process writes straight into the same stream, so a
long run is visible as it goes, not one sheet at the end. `project_run_python(source='',
path='', module='', argv=None, is_async=False, timeout=0, strip=())` is the same call from
Python and returns the exit code.

## 3. Check the result

* The exit code is the child's own; `124` means the timeout killed it.
* Output appears in the caller's stdout/stderr as it runs.
* For a long script, read the exit code, not the last printed line.
* A database or container check has its own page:
  [project_database.md](project_database.md) and
  [project_containers.md](project_containers.md).

## 4. If it fails

1. **`ModuleNotFoundError` on the very first import, although the file is run from the
   project's root** — running a module file directly by path puts **its directory** into the
   search path, not the project's root, and the shared library layer becomes invisible. Run
   such modules through `project_run.py -m <module>`: it assembles the `PYTHONPATH` itself.
2. **A flag written after the target goes to the wrong one** — the argument parsing takes the
   positional target before the remainder, so `-m <module> --flag` ends with a complaint of
   the launcher itself about an unfamiliar flag. The `--` separator gives everything after it
   to the child program: `-m <module> -- --flag`.
3. **A compound command with `cd` and a heredoc breaks on quotes** — code with apostrophes and
   `$` inside the shell's single quotes does not live, and the escaping multiplies with every
   level. The standard input (`-`) removes the question entirely.
4. **The run "passed", although the code fell** — the compound command returns the status of
   the last link, and an error inside is lost. `project_run_python()` returns the exit code of
   the child process, and `124` separates a fall from a timeout kill.
5. **From a deployment the orchestrator answers "service not started", although the container
   works** — it remembers the project by the directory where it was raised, and the
   deployment's directory is someone else's for it. Ask `config_root_main_root()`; the
   container search by the directory label is made exactly so.
6. **The shared layer in a separate checkout sees the wrong `.env`** — the root is taken from
   the position of its own file, and in a separate checkout that is the checkout's parent, not
   the project: the credentials and the addresses are laid on a concrete project only when the
   layer is connected as a submodule.
