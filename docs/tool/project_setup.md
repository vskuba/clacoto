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
| `project_venv` | create `.venv` and install the layer's `requirements-tools.txt` (normally `.clacoto/core/requirements-tools.txt`) |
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
cct list | find "<what you need>" | usage | stats | status | settings | projects
python -m clacoto.project.project_venv [root]
```

- `--claude-hooks` writes the hook dispatcher into the project `.claude/settings.local.json`;
  `--claude-hooks=user` writes it into `~/.claude/settings.json`.
- `--force-bin` recreates the `~/.local/bin/cct` link to the plugin entry point. A foreign file is
  not touched.
- `--with-rerank` installs the optional reranker into the current venv (normally the project `.venv`; a bare system python is refused) and makes it required.
- `--no-venv` skips creation and installation; it is a diagnosis run, not a way to make a bare
  Python import the layer.
- `--json` prints the answer as one JSON object. Exit code `0` means no `❌`; `1` means something
  needs fixing. `➖` is optional and does not change the code.
- `migrate` is a dry run without `--apply`. `--from-src` also moves a root `src/` tree; use it only
  when that tree holds tools, not ordinary application code.

## 3. How it works

`setup` ensures `.venv` and the layer dependencies first, then runs `init`, optionally writes
hooks, and ends with a checklist. New scaffold files are written only where missing; an existing
scaffold file is reported as `skipped`. Appendable files are edited: `.gitignore` gets the missing
lines, the `CLAUDE.md` section is appended or replaced, and `.clacoto/.env` gets missing keys. The
report marks created files `+`, appended, replaced or updated files `~`, and untouched files `=`. The files are:

- `.clacoto/tools/clacoto_/`: `__init__.py`, `clacoto_find.py`, `clacoto_env.py`,
  `clacoto_services.py`, `clacoto_doctor.py`, `clacoto_logs.py`, `clacoto_report.py`,
  `clacoto_release.py`;
- `.clacoto/tools/hello_/`: `__init__.py`, `hello_world.py`, and its test `hello_world_test.py`;
- `conftest.py`, `CLAUDE.md`, `.gitignore`, `.clacoto/.gitignore`, `.clacoto/.env`, and the layer key
  example `.env.example` (or `.clacoto/.env.example` when the project already has `.env.example`).

The appended `.gitignore` lines are `.env.local`, `.clacoto/.env`, `.recipe/`, `.venv`,
`__pycache__/`, `.claude/settings.local.json`, and `.clacoto/memory/local/`. The templates are
`src/clacoto/project/template/*.tmpl`; the `.tmpl` suffix keeps pytest and walkers from treating
the blanks as live code. The `CLAUDE.md`
section between the `clacoto:begin`/`clacoto:end` markers is replaced whole when stale; text outside
the markers stays byte for byte.

The checklist checks the `~/.local/bin/cct` link, the interpreter and its imports, the ignore lines, the machine
file `.clacoto/.env`, `CLAUDE.md`, the declarations, the search class, the project keys, `CLACOTO_NAME`, the hooks,
and the reranker. It marks `✅` done, `❌` needs fixing, and `➖` optional and not done; under a
non-`✅` line it prints a `↳` pointer to the exact command or file. It checks the deed, not just
the files: a probe query for search, key names against `.env`/`.env.local` of the main checkout (names only; a separate
note when `.env.local` is wider than `0600`), and the hooks actually present. The venv step creates
`.venv` with `uv venv` when `uv` is in `PATH`, otherwise with `python3 -m venv`, and installs
the layer's `requirements-tools.txt` (normally `.clacoto/core/requirements-tools.txt`). It does not touch a symlinked environment or an environment
named by `CLACOTO_PYTHON`; a `.venv` symlink is reported, not replaced. A second run is idempotent:
nothing changes and the picture is the same. `--json` returns `{ok, root, init, venv, hooks, checks}`.

The dispatcher resolves a short name in `.clacoto/tools/*/`, then in the layer, then in the
discovered tool collections; the first match wins, so a project's name wins over a layer
namesake. A full address is the canonical module path, for example
`cct clacoto.project.project_db`. `project_files` supplies the same inventory to setup, search,
and the dispatcher.

`cct migrate --apply` moves the old tool roots into `.clacoto/tools/` with `git mv`, fixes paths
in `conftest.py`, the pytest configuration (`pytest.ini`, `pyproject.toml`, `setup.cfg`, or
`tox.ini`), and the search class's `roots()`, and corrects the moved tools' `parents[N]` roots;
anything its simple pattern does not recognize is printed as `file:line` for a manual fix. For a
core-only project (no tools at all) it lays out the search declaration under
`.clacoto/tools/clacoto_/`. It stages its own edits and prints the commit command but does not
commit; the history is preserved. Without `--apply` it only prints the plan. Idempotent: what was
moved is not moved again. The old project-local `bin/project_ai` entry is retired; a project
still using it is reminded to migrate, and the current entry is the plugin's `cct`.

## 4. Worked example

A bare project with the layer submodule:

```bash
cd <project>
git submodule add <url>/clacoto .clacoto/core
.clacoto/core/src/clacoto/project/bin/cct_setup --claude-hooks
git add -A && git commit -m "Clacoto: project tools"
cct find "one-off database query"
```

With the plugin installed the same command is `cct setup --claude-hooks`. The setup output normally ends
with `summary: N ok, M fail` (a `.venv` failure adds its `❌` line after the summary); commit the scaffold and the machine file is not committed because
`.clacoto/.env` is ignored. If `--json` was used, read `ok` and the `checks` list instead of the
text.

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `ModuleNotFoundError: No module named 'clacoto_tools'` | The interpreter running setup has no layer dependencies. Run with `CLACOTO_PYTHON=<interpreter with clacoto-tools>`, or install the layer in that interpreter; `--no-venv` does not install anything. |
| `cct` is missing from `PATH` | Use the plugin entry, or put `~/.local/bin` on `PATH`. `--force-bin` repairs the link to the plugin entry; setup refuses to link a temporary checkout or a `.claude/worktrees/` path. |
| `❌ .venv` | Rerun `setup` without `--no-venv`; `python -m clacoto.project.project_venv` shows what is up with the environment. |
| `hooks are not written: the clacoto plugin is enabled` | The plugin already brings the same gates; a second copy would run each gate twice. Nothing is broken. |
| `migrate` reports findings | Read the dry-run plan, commit or stash your tree, then run `cct migrate --apply`. It does not commit for you. |
| `.env.example` was skipped | The project already owns that name; the layer example goes to `.clacoto/.env.example`. |
| A scaffold file is `skipped` | `init` never overwrites existing files. Edit the file by hand or diff the templates in `.clacoto/core/src/clacoto/project/template/`. |
| `setup` exits `1` | Read the `❌` lines; each carries the fix command or file. `➖` lines are optional. |
| The search probe fails with `no search roots` | The search class returns an empty roots list; declare roots in the search declaration. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          10f8e24b
project_files d58807fa
project_setup d2cc2462
project_tools 46d8ffac
project_venv  9b98cacb
-->
