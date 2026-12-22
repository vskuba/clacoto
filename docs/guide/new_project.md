# New project — found one from the common skeleton

> A new project is assembled, not invented: the shared layer and the panel pages are submodules,
> the application skeleton is copied from a neighbor, and the domain area is the only new code.
> This page is the founding checklist; the skeleton, the stack, and the test harness have their
> own pages.

Search: found a new project, project skeleton checklist, copy the application skeleton, connect the panel, first project from scratch

## 1. Before you start

You need a git host for the new repository, the clacoto layer repository, the `dashboard` panel
repository, a working neighbor project to copy the application skeleton from, and a host with
Docker. Decide the project prefix (it goes into compose service names, volumes, cookie names, and
the session secret) and the domain area before creating files.

What is taken from where:

| Layer | Source |
|-------|--------|
| shared libraries | the clacoto submodule, connected not copied |
| panel pages, sign-in, people, settings, seed, backups | the `dashboard` submodule, connected not copied |
| universal rules | a symlink to `.clacoto/core/docs` |
| application skeleton | `main_uvicorn.py`, compose, Dockerfile, and `pyproject.toml` of a neighbor |
| permissions catalog and domain area | written here; this is the new project |

The panel details and the exact connection are in [`new_project_skeleton.md`](new_project_skeleton.md).
The layout, containers, settings, migrations, docs, and deploy are in
[`new_project_stack.md`](new_project_stack.md). The suite is in
[`new_project_tests.md`](new_project_tests.md).

## 2. Steps

1. Create the repository and attach both submodules:
   ```bash
   git init -b master
   git submodule add <clacoto-url> .clacoto/core
   git submodule add <dashboard-url> dashboard
   cct setup --claude-hooks
   ln -s ../.clacoto/core/docs .claude/docs-common
   ```
   `cct setup` creates the project tools scaffold, `.clacoto/.env`, `conftest.py`, `CLAUDE.md`,
   and `.venv`. Without the plugin use the setup script as in
   [`getting_started.md`](getting_started.md).
2. Lay out the folders from [`new_project_stack.md`](new_project_stack.md); create empty `data/*`
   directories with `.gitkeep`.
3. Copy `docker/uvicorn/`, `docker-compose*.yml`, `main_uvicorn.py`, and `pyproject.toml` from a
   neighbor. Replace the project name in compose services, volumes, the session cookie, and
   `SESSION_SECRET_KEY`.
4. Write `.env`, `.env.dist`, and `.env.local`; put ports in `.env`, not `.env.local`, because
   compose substitution does not read `.env.local`. Check free ports first:
   `ss -ltn | awk '{print $4}' | grep -oE '[0-9]+$' | sort -nu`. The variable list and the port
   rule are in [`new_project_stack.md`](new_project_stack.md).
5. Install the application requirements into the `.venv` that setup created. Use the installer
   that created it: `uv pip install --python .venv/bin/python -r ...` when `uv` is available,
   otherwise `.venv/bin/python -m pip install -r ...`:
   ```bash
   uv pip install --python .venv/bin/python -r docker/uvicorn/requirements.txt -r requirements-dev.txt
   ```
   The system Python is closed for installation and does not hold the app's packages.
6. Write the permissions catalog in `.clacoto/tools/auth_/auth_access.py` (`PanelAccess`) and a
   thin `auth.py` with the short names. Storage is custom only if the schema diverged from the
   default. See [`new_project_skeleton.md`](new_project_skeleton.md).
7. Add the first migration `<stamp>_initial_schema.sql` with `user`, `user_access_token`, and
   `setting`; `token` is `VARCHAR(64)`. The migration rules are in
   [`new_project_stack.md`](new_project_stack.md).
8. Connect the panel skeleton and your own page routes; do not forget the four things in the
   skeleton's "asks but stays silent" table.
9. Raise the stack and sign in with your eyes: `docker compose up -d`, the sign-in page, the seed
   account, and every skeleton page.
10. Wire the suite: the generated root `conftest.py` puts the tools and the layer on the path; the
    app's `tests/conftest.py` uses the shared harness and must import `config_get` first. See
    [`new_project_tests.md`](new_project_tests.md).
11. Extend the `CLAUDE.md` that setup created with the project overview, how to run, key files, and
    the docs index. Put project internals in `.claude/docs/`.
12. If the project calls a neighbor, create a service account there with a narrow role and put its
    token in this project's `.env.local`.

## 3. Check

```bash
cct setup --json
cct find "say hello"
docker compose up -d
python -m clacoto.project.project_test
```

`setup` must have no `❌`; `find` must return the example tool; `compose up` must leave the
sign-in page reachable; the suite must be green. Open the sign-in page and every panel page in a
browser and check the frame and the console, not only the HTTP status: a page can serve `200`,
draw fully, and still have an empty role choice or an `undefined` field.

## 4. If it fails

| Symptom | Cause and fix |
|---------|---------------|
| `ModuleNotFoundError: No module named 'clacoto_tools'` | Setup ran with an interpreter that cannot import the layer. Use the plugin's `cct`, or set `CLACOTO_PYTHON`; see [`getting_started.md`](getting_started.md). |
| `ModuleNotFoundError: No module named 'httpx'` | The application requirements were not installed into `.venv`; step 5. |
| `docker compose up` fails with `all predefined address pools have been fully subnetted` | The machine ran out of Docker subnets; add a subnet in the local override. See [`new_project_stack.md`](new_project_stack.md). |
| The sign-in page loops or another project logs you out | The cookie name or `SESSION_SECRET_KEY` is shared with a neighbor; make both project-specific. |
| A panel page serves `200` but does nothing | The role endpoint, `email` field, `runtime_tables`, or `base.html` menu is missing; see the skeleton page. |
| The suite says `no MYSQL_PORT_HOST/UVICORN_PORT` | The ports are not in `.env`, or `tests/conftest.py` does not import `config_get` first; see [`new_project_tests.md`](new_project_tests.md). |
| A migration is not applied | It must run in the application `lifespan`; check the startup log and the migration file name. |
| A shared page is not found | The template/static pair was not given the `dashboard` shared directory; see the skeleton page. |
| `.claude/docs-common` edits go to the wrong repository | It is a symlink to the shared layer; commit there, not in the project. |

## 5. What to read next

| Question | Page |
|----------|------|
| Panel pages, permissions catalog, what the skeleton asks | [`new_project_skeleton.md`](new_project_skeleton.md) |
| Folder layout, containers, settings, migrations, docs, deploy | [`new_project_stack.md`](new_project_stack.md) |
| The suite and the `conftest.py` order | [`new_project_tests.md`](new_project_tests.md) |
| Project tools and the module contract | [`project_tools.md`](project_tools.md) |
| Configuration layers and keys | [`project_config.md`](project_config.md) |
| Naming, splitting files | [`code.md`](../rule/code.md), [`code_structure.md`](../rule/code_structure.md) |
| Migrations, DDL, idempotency | [`database.md`](../rule/database.md), [`database_migrations.md`](../rule/database_migrations.md) |
| The panel skeleton internals | [`panel.md`](panel.md) |
| The shared layer | [`clacoto.md`](clacoto.md) |
