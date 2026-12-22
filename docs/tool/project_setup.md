# Project setup — one command to lay out the tools and prove the project is ready

> `cct setup` is the idempotent door into a clacoto project: it creates the scaffold and `.venv`,
> installs the layer requirements, optionally merges Claude Code hooks, then prints a checklist whose
> exit code is the answer. `cct init` lays out files only; `cct migrate` moves an old layout.

Search: set up a project with cct, prepare a clacoto project, project readiness checklist, create project tools scaffold, project venv and hooks

## 1. What it is for

Four modules work as one setup path:

| Module | Job |
|--------|-----|
| `project_setup` | `setup`: init, environment, hooks, readiness checklist |
| `project_venv` | create `.venv` and install `.clacoto/core/requirements-tools.txt` |
| `project_tools` | the `cct` dispatcher: `setup`, `init`, `migrate`, `list`, `find`, `usage`, `stats`, `status`, `settings`, or a module |
| `project_files` | the leaf that knows the fixed file names, the scaffold, and the inventory; no CLI |

Use them in this order: attach the submodule, run `setup`, then use `cct list` and `cct find`.
The attach steps and the clone/detach procedure are in [`../guide/getting_started.md`](../guide/getting_started.md).

## 2. Commands

Run from the project root. The plugin entry is `cct`; without the plugin the same setup is
`.clacoto/core/src/clacoto/project/bin/cct_setup`, and the dispatcher is
`python -m clacoto.project.project_tools`.

```bash
cct setup [--claude-hooks[=project|user]] [--force-bin] [--with-rerank]
          [--no-venv] [--json] [--root DIR]
cct init [--root DIR]
cct migrate [--apply] [--submodule] [--layout] [--from-src] [--compat-link]
cct list | find "<what you need>" | usage | stats | status | settings
python -m clacoto.project.project_venv [root]
```

- `--claude-hooks` writes the hook dispatcher into the project `.claude/settings.local.json`;
  `--claude-hooks=user` writes it into `~/.claude/settings.json`.
- `--force-bin` recreates the `~/.local/bin/cct` link to the plugin entry point. A foreign file is
  not touched.
- `--with-rerank` installs the optional reranker into the current `.venv` and makes it required.
- `--no-venv` skips creation and installation; it is a diagnosis run, not a way to make a bare
  Python import the layer.
- `--json` prints the answer as one JSON object. Exit code `0` means no `❌`; `1` means something
  needs fixing. `➖` is optional and does not change the code.
- `migrate` is a dry run without `--apply`. `--from-src` also moves a root `src/` tree; use it only
  when that tree holds tools, not ordinary application code.

## 3. How it works

`setup` runs `init`, then ensures `.venv` and the layer dependencies, optionally writes hooks, and
ends with a checklist. The scaffold is written only where a file is missing; existing files are
reported as `skipped`. The files are:

- `.clacoto/tools/clacoto_/`: `clacoto_find.py`, `clacoto_env.py`, `clacoto_services.py`,
  `clacoto_doctor.py`, `clacoto_logs.py`, `clacoto_report.py`, `clacoto_release.py`;
- `.clacoto/tools/hello_/hello_world.py` and its test next door;
- `conftest.py`, `CLAUDE.md`, `.gitignore`, `.clacoto/.gitignore`, `.clacoto/.env`, and the layer key
  example `.env.example` (or `.clacoto/.env.example` when the project already has `.env.example`).

The checklist checks the `~/.local/bin/cct` link, the interpreter and its imports, the ignore lines, the machine
file `.clacoto/.env`, `CLAUDE.md`, the declarations, the search class, the project keys, the hooks,
and the reranker. The venv step creates `.venv` with `uv venv` when `uv` is in `PATH`, otherwise
with `python3 -m venv`, and installs `.clacoto/core/requirements-tools.txt`. It does not touch a
symlinked environment or an environment named by `CLACOTO_PYTHON`.

The dispatcher resolves a short name in `.clacoto/tools/*/`, then in the layer; a full address is
the canonical module path, for example `cct clacoto.project.project_db`. A name found twice is
refused and asks for the full one. `project_files` supplies the same inventory to setup, search,
and the dispatcher.

## 4. Worked example

A bare project with the layer submodule:

```bash
cd <project>
git submodule add <url>/clacoto .clacoto/core
.clacoto/core/src/clacoto/project/bin/cct_setup --claude-hooks
git add -A && git commit -m "Clacoto: project tools"
cct find "one-off database query"
```

With the plugin installed the same command is `cct setup --claude-hooks`. The setup output ends
with `summary: N ok, M fail`; commit the scaffold and the machine file is not committed because
`.clacoto/.env` is ignored. If `--json` was used, read `ok` and the `checks` list instead of the
text.

## 5. What goes wrong

| Symptom | Cause and fix |
|---------|---------------|
| `ModuleNotFoundError: No module named 'clacoto_tools'` | The interpreter running setup has no layer dependencies. Run with `CLACOTO_PYTHON=<interpreter with clacoto-tools>`, or install the layer in that interpreter; `--no-venv` does not install anything. |
| `cct` is missing from `PATH` | Use the plugin entry, or put `~/.local/bin` on `PATH`. `--force-bin` repairs the link to the plugin entry; setup refuses to link a temporary checkout or a `.claude/worktrees/` path. |
| `❌ .venv` | Rerun `setup` without `--no-venv`; `python -m clacoto.project.project_venv` shows what is up with the environment. |
| `hooks are not written: the clacoto plugin is enabled` | The plugin already brings the same gates; a second copy would run each gate twice. Nothing is broken. |
| `migrate` reports findings | Read the dry-run plan, commit or stash your tree, then run `cct migrate --apply`. It does not commit for you. |
| `.env.example` was skipped | The project already owns that name; the layer example goes to `.clacoto/.env.example`. |
| A scaffold file is `skipped` | `init` never overwrites existing files. Edit the file by hand or diff the templates in `.clacoto/core/src/clacoto/project/template/`. |
| `setup` exits `1` | Read the `❌` lines; each carries the fix command. `➖` lines are optional. |
