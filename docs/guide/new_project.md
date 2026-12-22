# New Project — the skeleton of a new project

> The ecosystem projects are built the same way: FastAPI + SSR pages, MySQL with
> yoyo migrations, session authorization, a shared libraries submodule,
> docker-compose with the same set of services. A new project is **not invented
> from scratch** — this skeleton is taken, and the domain part is what stays your
> own in it.
>
> The document is compiled by comparing three working projects: what matched in all
> of them is the skeleton; where they diverged — said separately and with the reason.

## 1. What is copied and what is written anew

| Layer | Where it comes from |
|------|----------------|
| Shared libraries | the `clacoto` submodule — connected, not copied (`guide/clacoto.md`) |
| **The whole panel pages** | **the `dashboard` submodule — connected, not copied** (§1.1) |
| Universal rules | a symlink to `.clacoto/core/docs` — not copied (§7) |
| The application skeleton | `main_uvicorn.py` of a neighboring project — edited for your own routers |
| The folder layout | §2, repeats unchanged |
| Compose and Dockerfile | §4, service names and ports change |
| The permissions and roles catalog | **written your own** — domain knowledge (§1.1) |
| **The domain area** | **written anew — this is the new project itself** |

The rule is simple: **if the code is not about the domain — it is already written.**
Search in `clacoto`, in `dashboard`, and at the neighbors before writing.

### 1.1 ⚠⚠ You do NOT need to write sign-in, people, settings, seed, and backups

They are no longer copied from a neighbor — they arrive as the `dashboard`
submodule together with their pages, endpoints, and storage. Measured on the latest
installation: **connecting takes about 40 lines in `main_uvicorn.py` and five
routes** versus the several hundred lines that were copied before.

| What `dashboard` gives | Ready |
|----------------------|---------|
| `panel_auth*` | sign-in by session and token, route dependencies, three `/auth` points |
| `panel_user*` | the `/admin/user` page, `/api/users` endpoints, domain restrictions |
| `panel_setting_api` | installation values, the panel's time zone |
| `panel_seed_api`, `panel_backup_api` | table transfers and database dump with pages |
| `panel_static`, `panel_template` | serving and templates with "own directory first" |
| `panel_access`, `panel_store` | the **mechanism** of permissions and storage |

The project writes exactly three things toward them:

1. **the permissions catalog** — which permissions exist and what a role contains
   (`PanelAccess`).
   ⚠⚠ It does not travel to the shared layer under any conditions: `panel:work`,
   `install:manage` are names of a foreign domain;
2. **`base.html` with your own menu** — the shared page does `{% extends "base.html" %}`
   and takes **yours**, so your menu does not prevent it from being shared;
3. **what the skeleton asks for but does not have** — see §3.2. This is the main
   source of quiet breakage on a new installation.

Your own people storage (`PanelUserStore`) is needed only if the schema diverged
from the default "role as a string in `user.role`".

⚠ Do not copy `.clacoto/tools/auth/` from a neighbor wholesale: there are adapter
doors to the skeleton under its call count. A new installation will get by with
`auth_access.py` (the catalog) and a thin `auth.py` (short names) — see §3.1.

## 2. The folder layout

```
<project>/
    CLAUDE.md                    the agent's entry point: what the project is, where to look
    main_uvicorn.py              the application build: middleware, routers, static, migrations
    docker-compose.yml           services
    docker-compose.override.yml  local differences, does not go into git
    docker-compose.override.yml.dist   an override sample for a new developer
    pyproject.toml               dependencies and pytest settings
    deploy.sh                    deployment to prod

    .claude/
        docs/                    this project's internals
        docs-common/             universal rules (a copy, see §7)

    .clacoto/
        src/
            auth/                sign-in, sessions, roles, passwords
            clacoto_tools/mysql_/repository/    repositories over AbstractRepository
            uvicorn/routers/     HTTP points, one file per subsystem
            <domain>/            domain logic — its own for each project
        worker/                  background handlers (if needed)

    data/
        uvicorn/template/        Jinja2 templates of SSR pages
        uvicorn/public/          static: js, css, vendor
        seeds/                   SQL data snapshots
        backups/                 database dumps
        logs/                    logs

    migrations/                  yoyo SQL migrations, name — a timestamp
    scripts/                     one-off and service scripts
    docker/uvicorn/              dockerfile and requirements.txt
    tests/                       the integration suite
```

The `data/`, `logs/`, `backups/` folders hold **data, not code**: their paths are
set by variables (`DATA_DIR`, `LOG_DIR`), so they do not diverge between the
container and the host.

## 3. The application skeleton

`main_uvicorn.py` is built to one template — in two neighboring projects it
matches almost line by line, including the middleware function name:

```python
middleware = [
    Middleware(SessionMiddleware, secret_key=config_get('SESSION_SECRET_KEY', '<project>-dev'),
               session_cookie='<project>_session'),
    Middleware(BaseHTTPMiddleware, dispatch=main_uvicorn_auth_middleware),
]
app = FastAPI(lifespan=lifespan, middleware=middleware)
```

### 3.1 Connecting the panel skeleton is the whole "ready" layer

```python
# ⚠⚠ Templates and static are searched in TWO directories: yours first, shared after.
#    Without `shared` a shared page simply is not found.
app.state.jinja2_template = panel_template_env(
    os.path.join(DATA, 'template'), shared=os.path.join(ROOT, 'dashboard', 'template'))
app.mount('/static', panel_static_files(PUBLIC_DIR, shared=SHARED_DIR), name='static')
app.state.jinja2_template.env.globals['static_url'] = lambda path: panel_static_url(
    path, PUBLIC_DIR, shared=SHARED_DIR)

app.include_router(panel_auth_api_router())
app.include_router(panel_setting_api_router())
app.include_router(panel_user_api_router(extra_fields=('email',)))
app.include_router(panel_seed_api_router(runtime_tables=(...), title='<project>'))
app.include_router(panel_backup_api_router())
```

⚠⚠ **The pair of directories `(PUBLIC_DIR, SHARED_DIR)` is computed once and is
called by name.** Static serving and its version stamp must look at the same
directories in the same order: if they diverge — the stamp is computed over one
file and another one is served, and the ES module from `dashboard` gets stuck in
the tab's cache forever (`guide/panel.md`, §11). Two identical `os.path.join` in two
calls keep this on the editor's attention, and such pairs diverge silently.

⚠ The skeleton routers are handed over **as a function**, not a module variable:
two applications in one process (that is how tests live) would get one object with
the routes already attached.

⚠⚠ **The permissions catalog and storage are connected at the import of
`.clacoto/tools/auth/auth.py`, not in `lifespan`.** Dependencies like
`auth_required` are called by tests that do not raise the application: connect the
agreement at startup — in such runs the permissions remain uncreated, that is
**full for everyone**, and a negative test turns green without checking anything.

### 3.2 ⚠⚠ What the skeleton asks of the project — and, not receiving, stays silent

The most expensive class of errors on a new installation: the page serves `200`,
draws whole and **does not work**. No failure, no log entry.

| Page | What it expects | Not given — what is visible |
|----------|-----------|---------------------|
| `/admin/user` | the `GET /role/list` endpoint → `{'result':[{'id','name'}]}` | the role **choice is empty**, a role cannot be assigned |
| `/admin/user` | the `email` key in the `/api/users` response | the field shows the string **`undefined`** |
| `/admin/seed` | `runtime_tables` as an argument | the working tables are marked for transfer |
| any | the project's `base.html` with a menu **and `groupMap`** | the section in the header is not highlighted |

⚠⚠ `email` **must not be removed by your copy of the template**: `user.js` writes
into the field without a `null` check, and removing the element drops the card
opening entirely. Simpler to create the column — `extra_fields=('email',)` plus
your own storage.

⚠ Endpoints an installation does not have (`/node/list`) are asked by the page
gently and the failure is swallowed. This is by design, but it also hides a
forgotten endpoint: **check by the frame and the console, not by the response code**.

The mandatory minimum:

1. **Sessions** — `SessionMiddleware` with a secret from `.env`; your own cookie
   name, otherwise projects on one domain erase each other's sessions.
2. **Authorization by one middleware** — `main_uvicorn_auth_middleware`: closes
   everything except the whitelist of paths (login, static, health).
3. **Migrations at startup** — `mysql_migration_up()` in `lifespan`, before the
   routers come up.
4. **A unified error format** — the `RequestValidationError` handler, so the client
   gets the same contract (`rule/api.md`).
5. **Static and templates** — `StaticFiles` + `Jinja2Templates`, pages are rendered
   on the server (`rule/frontend.md`).

⚠️ **We do not serve bare JSON to the browser.** The answer to an unauthorized
request of a page is a redirect to sign-in, not `{"detail": "Not authenticated"}`:
a person sees a white screen with text and does not understand what to do.

## 4. Containers

The minimal set of services, common to all projects:

| Service | Why |
|--------|-------|
| `<prefix>_uvicorn` | the application itself |
| `<prefix>_mysql` | the database |
| `<prefix>_phpmyadmin` | look at the database with your eyes |
| `<prefix>_redis` | queues and cache — if there is background work |
| `<prefix>_caddy` | HTTPS outward — if the project faces the internet itself |

**Service names with the project prefix.** On the server projects live side by side,
and `mysql` without a prefix — a name collision and a foreign container at hand.
The same with volumes.

One base image for all projects — `python:3.11-slim`. The shared dependency core:

```
fastapi uvicorn jinja2 python-multipart python-dotenv
aiomysql pymysql yoyo-migrations
bcrypt cryptography itsdangerous
httpx python-json-logger
```

**One** project publishes ports outward — the one standing at the front. The others
go through its reverse proxy: two Caddies on one host would fight over 80/443.

## 5. Settings

Three layers, the order matters (`rule/env_config.md`):

| File | What is in it | In git |
|------|-----------|-------|
| `.env` | the installation's working values | **no** |
| `.env.local` | secrets and local differences | **no** |
| `.env.dist` | a sample: all keys, values empty | **yes** |

Verified in all three projects: `.gitignore` has `.env`, `.env.local`, `.env.prod`,
and only `.env.dist` is under version control. Hence the rule: **created a new
variable — write it into `.env.dist`**, otherwise only whoever digs into the code
will learn about it. Prod gets its `.env` not from the repository (`rule/deploy_blue_green.md`).

The variables every project has:

```bash
DATA_DIR=  LOG_DIR=      # where data and logs live
MYSQL_HOST= MYSQL_PORT= MYSQL_PORT_HOST= MYSQL_USER= MYSQL_PASSWORD= MYSQL_DATABASE=
PHPMYADMIN_PORT=
SESSION_SECRET_KEY=      # its own for each project
ADMIN_USERNAME= ADMIN_PASSWORD=
```

`MYSQL_PORT` — **container** (3306), `MYSQL_PORT_HOST` — the one visible from the
host. Mixing them up is a classic: the application in the container goes by the
internal one, scripts from the host by the external one.

`APP_ENV` (`local` / `prod`) is created when the first "prod-only" branch appears —
a prod stub, another address, a disabled run. Until such exist, the variable is not
needed: of the three projects only one has it.

A project that uses a neighbor adds its address and token:

```bash
HUB_URL=            # the address of the hub project
HUB_TOKEN=          # the token of a service account with narrow rights
```

**The service account is narrow.** Not an admin: the neighbor gets a role exactly
for what it calls (`rule/auth.md`).

## 6. The database and migrations

- Schema and data — **only by migrations** yoyo (`rule/database.md`), applied at
  application startup.
- The file name — a timestamp with seconds: `date +%Y%m%d%H%M%S`, then a short
  description. Two files with one stamp yoyo applies in an undefined order.
  ⚠️ Sequential numbering (`0001.sql`, `0002.sql`) remained in one project
  historically and **does not suit a new one**: the project is worked on in
  parallel, two branches take one number, and the conflict shows up only at merge.
  A timestamp diverges by itself.
- The initial schema — one file `<stamp>_initial_schema.sql`, then only edits on top.
- Every migration is **idempotent**: MySQL does not know `ADD COLUMN IF NOT EXISTS`,
  so via `information_schema` + `PREPARE`, and `UPDATE` guards itself with an "already
  applied" marker.
- Data for development — `data/seeds/`, a snapshot separate from the schema
  (`rule/backup.md`).

## 7. Documentation

```
.claude/docs-common ->   a symlink to ../.clacoto/core/docs — shared rules, one source
.claude/docs/            this project's internals
CLAUDE.md                the entry point: what the project is, key files, the docs index
```

The shared rules are **not copied** but connected with the submodule:

```bash
ln -s ../.clacoto/core/docs .claude/docs-common
```

`CLAUDE.md` is built the same way: project overview → how to run → key files → the
index of `docs/` and `docs-common/`. The agent reads it first, so the index is not
ornament: without it the agent greps around and finds the wrong thing.

It was not always so, and the reason for the move is exactly this: while the folder
was copied, the copies diverged. Live, `rule/code.md` had drifted between projects
by 67 lines — an edit was made in one and not carried over. Now the source is one,
and an edit arrives with a submodule update.

⚠️ **An edit through a symlink is an edit of the shared repository.** The file
opened as `.claude/docs-common/code_rules.md` physically lies in `clacoto`: the
commit goes there, and every project will see the change. Project-specific matters
have no place here.

## 8. Deploy

One scheme for all projects: **archive → ssh → image build → raise → check**
(`rule/deploy_blue_green.md`). In `deploy.sh` of a neighboring project it is already written —
take it from there, the names and addresses change.

What is important not to lose when copying:

- **`.env` does not travel** in the archive: prod has its own, and overwriting
  erases the prod secrets.
- Do not drag `.git`, `logs`, `backups`, `node_modules` — the archive swells by an
  order of magnitude.
- The image is built **before** stopping the containers: a build fails more often
  than a raise, and it must fail on a working project.
- After the raise — a live check, not "the command completed": the page's response
  code.

A project under a shared reverse proxy does not publish its ports outward — it gets
a name on the neighbor's domain.

## 9. The founding checklist

The order is verified on a live founding: from an empty folder to a working panel
with pages for people, settings, seed, and backups — about an hour.

1. The repository and **two** submodules:
   ```bash
   git init -b master
   git submodule add <url>/clacoto .clacoto/core
   git submodule add <url>/dashboard dashboard
   ln -s ../.clacoto/core/docs .claude/docs-common
   ```
   ⚠ A symlink, not a copy: copies diverge, verified.
2. Lay out the folders per §2; create empty `data/*` with `.gitkeep`.
3. Copy from a neighbor and rename: `docker/uvicorn/`, `docker-compose*.yml`,
   `main_uvicorn.py`, `pyproject.toml`. **Replace the project name everywhere**:
   the compose services, volumes, the session cookie, `SESSION_SECRET_KEY`.
4. Write `.env` and `.env.dist`; passwords go into `.env.local` (it is in
   `.gitignore`).
   ⚠⚠ **The ports go into `.env`, not `.env.local`**: the `${...}` substitution is
   done by docker, and it does not read `.env.local` at all. Check free ports in
   advance:
   `ss -ltn | awk '{print $4}' | grep -oE '[0-9]+$' | sort -nu`.
5. The permissions catalog: `.clacoto/tools/auth/auth_access.py` (`PanelAccess`) and
   a thin `auth.py` (§1.1, §3.1). Storage — only if the schema diverged from the default.
6. The first migration `<stamp>_initial_schema.sql`: `user`, `user_access_token`,
   `setting`. ⚠⚠ `token` — `VARCHAR(64)`: the value is 43 characters, a narrower
   column cuts it **silently** (`guide/panel.md`, §3).
7. Connect the panel skeleton and your own page routes (§3.1), not forgetting §3.2.
8. Raise it and **sign in with your eyes**: `docker compose up -d`, the sign-in
   page, the account from the seed, every skeleton page.
9. **`.venv` on the host** — without it neither the suite nor the inspection tools
   run:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r docker/uvicorn/requirements.txt -r requirements-dev.txt
   ```
   ⚠ The system python is closed for installation (PEP 668), and the project's
   packages are not needed by it.
10. The suite: `pyproject.toml` with `pythonpath = [".", ".clacoto", ".clacoto/core"]`,
    `tests/conftest.py` on the shared harness (`clacoto-tools/docs/tool/tests_panel.md`). ⚠⚠ The line order
    in it is critical — §10.
11. `CLAUDE.md` and `.claude/docs/`: overview, run, key files, the docs index.
12. If the project visits a neighbor — create a service account there with a narrow
    role and put its token into your `.env.local`.

## 10. ⚠⚠ `conftest.py`: three lines whose order decides everything

The suite goes over HTTP to the raised panel, and two things are read **at module
level**, that is at the first import of anything:

```python
from config.config import config_get          # ← FIRST: it is what reads `.env`

CONFTEST_DB_PORT = config_get('MYSQL_PORT_HOST', '')
CONFTEST_PORT = config_get('UVICORN_PORT', '')
if not CONFTEST_DB_PORT or not CONFTEST_PORT:
    raise RuntimeError('no MYSQL_PORT_HOST/UVICORN_PORT: the suite needs a `.env`')

from tests_.tests_db import tests_db_reachable
tests_db_reachable(CONFTEST_DB_PORT)                                    # the database address
os.environ.setdefault('BASE_URL', f'http://localhost:{CONFTEST_PORT}')  # the panel address
```

⚠⚠ **`config_get` is imported first, and this is not a matter of taste.** It reads
`.env` at import; without it `os.getenv('MYSQL_PORT_HOST')` on a clean shell is
**empty** — nobody hands the environment to the suite (compose hands the config to
the container, the host does not). Caught by experience: the port was taken from a
fallback number in the code and matched `.env` by chance, and change it in `.env` —
the suite silently went to the old address.

⚠⚠ **`BASE_URL` is mandatory.** The harness default is `http://localhost:8000`,
that is the port **inside** the container, which is not visible from the host.

⚠ **There should be no fallback values for the ports**: their only address is
`.env`, a second number in the code is "one value in two places". Empty — fail with
words.

⚠ The network guard must be **granted your panel**: the `http_mock_guard` default
is an empty list, that is "nowhere", and without a permission it knocks down every
test at the first request.

## Pitfalls

1. **Service names without the project prefix** — on a shared server they will
   collide with others
2. **A shared session secret or a shared cookie name** — projects on one domain
   kick each other out of the session
3. **Two reverse proxies on one host** — a fight over 80/443; only one faces outward
4. **`.env` traveled with the deploy** — prod secrets erased, and this is learned
   from the fallen integrations
5. **`MYSQL_PORT` mixed up with `MYSQL_PORT_HOST`** — the application in the
   container does not see the database or the scripts from the host do not see it
6. **`docs-common` created as a copy, not a symlink** — copies diverge, verified
7. **Copying `clacoto` instead of a submodule** — edits stop reaching the neighbors
8. **Your own implementation of what exists in `clacoto`** — a second road that will
   diverge from the first at the first edit
9. **Sign-in and people written by hand** — they are ready in `dashboard` (§1.1);
   hundreds of copied lines that will diverge from the skeleton at its first edit
10. **`dashboard` put into `PYTHONPATH`** — its `src/` merges with the project's
    `.clacoto/tools/` into one namespace package, and a file with a matching name
    silently shadows another.
    The import goes **from the project root**: `from dashboard.src.panel… import …`
11. **The skeleton connected, but §3.2 forgotten** — the page serves `200`, draws
    and does not work: an empty role choice, `undefined` in a field. No error, no
    log
12. **`.main-wrapper` taken as the wrapper of an ordinary page** — in the shared
    `common.css` it is `display: flex; height: 95%`, a two-panel page container:
    the heading and content stand in a row and stretch over the whole screen
13. **Your static file name matched a shared one** — the project wins, and the
    shared page silently gets a foreign script. Check before moving:
    `ls dashboard/css/<name>.css dashboard/js/<name>.js`
14. **`.venv` not created** — the inspection tools fail with `ModuleNotFoundError: httpx`,
    and this looks like a layer failure, not an uncreated environment
15. **Checked by response code, not by the frame** — `200 OK` says nothing about
    what a person saw; half of the page breakages are silent in the console and in
    the log

### ⚠ `docker compose up` fails with `all predefined address pools have been fully subnetted`

Not a project failure: the machine ran out of docker addresses. A daemon without
`daemon.json` hands out networks from `172.17.0.0/12` by /16 (fifteen of them) and
from `192.168.0.0/16` in pieces — where three dozen projects live side by side, no
free ones remain.

Expanding `default-address-pools` is not cheap: the pools are re-read only by a
**full daemon restart**, that is a downtime of all the machine's containers,
including others.

Healed by a network address explicitly, and **in the local override**, not in the
prod file — it is a property of the machine, and on prod the pools are free:

```yaml
networks:
  <project>-net:
    ipam:
      config:
        - subnet: 172.28.0.0/24
```

⚠ The `10.x` range is not taken at random: docker's pools do not touch it at all.
Check that it is free — `ip route`; `192.168.0.0/16` is often the machine's real
network, and seizing its addresses will leave the host without internet.

## What to read next

| Question | File |
|--------|------|
| What is already in the shared layer | `guide/clacoto.md` |
| **The panel skeleton's internals: agreements, seed, restrictions** | **`guide/panel.md`** |
| **What lives in the pages skeleton and under which permissions** | **`dashboard/README.md`** (in the submodule itself) |
| **The suite harness: clients, guards, cleanup** | **`clacoto-tools/docs/tool/tests_panel.md`** |
| Where to write: a library or a tool | `rule/llm_tool.md`, §1 |
| Naming, splitting files | `rule/code.md` |
| The answer and error contract | `rule/api.md` |
| Sessions, roles, permissions | `rule/auth.md` |
| Migrations, DDL, idempotency | `rule/database.md` |
| Seed versus backup | `rule/backup.md` |
| The `.env` layers, secrets | `rule/env_config.md` |
| SSR pages, dependencies locally | `rule/frontend.md` |
| The deploy order, rollback | `rule/deploy_blue_green.md` |
| Clacoto itself: its environment, versions, releases | `tool/deploy_integrate.md` |
| The test suite and the account | `rule/testing.md` |
| The format of the documentation itself | `rule/pattern_docs.md` |
