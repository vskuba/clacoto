# Config environment — read the environment, the registry, the machine file, and the project root

> One owner for environment variables, the layered `.env` files, the per-project `.clacoto/.env`, and the root resolver.

Search: read environment variable from project, env registry and generated docs, machine settings file, env over setting over default

## 1. What it is for

`config_` reads the base `.env` layer and the machine overlay `.env.local`. `config_env` is the
registry of every variable the layer reads: exact names and `*` families, purpose, default,
secret flag, owner, and the generated docs page. `config_local` loads the gitignored
`<project>/.clacoto/.env` and builds its template. `config_root` resolves the layer root, the
project root, and the main checkout of a worktree. `config_root_package` resolves the package
root for release placement (a plugin subfolder or a single package) and keeps `clacoto-tools` as
its own package member. `config_root_project` and `config_root_project_main` resolve the project
folder for checking tools: the nearest ancestor carrying `.clacoto/` or
`.claude-plugin/plugin.json` up to the git root, falling back to that git root; a
`pyproject.toml` alone never makes a project. `config_root_project_main` maps a worktree to the
main checkout while keeping a plugin subfolder.

For `config_local_get`, precedence is the real environment, then the machine file
`<project>/.clacoto/.env`, then the passed default, then the registry default. `config_get`
reads the process environment, with `.env.local` overriding `.env` when the layer loads them.
Loading `config_` also merges `.clacoto/.env` values into the environment for keys the process
did not start with, on top of the app's `.env`/`.env.local`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.config_.config_env --names
PYTHONPATH=clacoto-tools python -m clacoto_tools.config_.config_env --repo PATH
PYTHONPATH=clacoto-tools python -m clacoto_tools.config_.config_env --extensions
PYTHONPATH=clacoto-tools python -m clacoto_tools.config_.config_env --docs
PYTHONPATH=clacoto-tools python -m clacoto_tools.config_.config_env --check clacoto-tools/docs/reference/env_registry.md
```

`--docs` prints the generated registry page; `--check PATH` exits non-zero on drift. The
registry is also checked by the precheck and read by `config_local` for its template.

Synthetic repositories for these checks come from `git_test_helpers.py`.

## 3. How it works

`CONFIG_ENV_VARS` holds exact names and `*` families; a family is matched with `fnmatch`. A row names
the purpose, default, secret flag, owner, whether the variable belongs in the project machine file, and,
for a deprecated name, the rename it answers for with its dates: the alias registry derives its row from
them. The lint and the channel guard report a name the registry does not have.

An extension declares its variables through the `clacoto_env` entry point or a repo-local
`.clacoto/env.json`. The file is the fallback for a plugin checked out by path, without package metadata.

## 4. Worked example

See which names a project declares and whether the committed registry page is current:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.config_.config_env --repo .
PYTHONPATH=clacoto-tools python -m clacoto_tools.config_.config_env --check clacoto-tools/docs/reference/env_registry.md
```

If the check fails, regenerate the page with `--docs` and commit the result. Do not hand-edit
the generated table.

## 5. Known problems

- The generated `reference/env_registry.md` is not a source file. Change the registry and
  regenerate; a manual edit is drift.
- A value equal to the generic default in `.clacoto/.env` reads as unset. It states the default,
  not a local choice.
- `config_root` resolves a checkout by the module's own location. A pip install falls back to
  walking up from the working directory, bounded by project markers.
- `CLACOTO_PROJECT_ROOT` overrides every project-root resolution (the layer and checkout lookups
  do not read it). A wrong value sends every project file lookup elsewhere.
- An extension can declare variables through the `clacoto_env` entry point or a committed
  `.clacoto/env.json`. The base registry never names the extension.
- A read that the lint reports as undeclared belongs in `CONFIG_ENV_VARS` or in the extension's
  declaration. `config_env_known(name, root='')` gives the same answer from code.
- An extension's variable that is missing: `--extensions` and `--repo PATH` show what was discovered.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3ae001b0
config        b8127450
config_env    b3ae8d57
config_local  179ea72f
config_root   44f40214
git_test_helpers 01572024  unverified
-->
