# New Project — the scaffold of a new project

> The ecosystem's projects are built the same way: FastAPI + SSR pages, MySQL with yoyo migrations,
> session authorization, a shared submodule of libraries, docker-compose with an identical set
> of services. A new project is **not invented from scratch** — this scaffold is taken, and only the
> domain part stays custom in it.
>
> The document is assembled by comparing three working projects: what matched in all of them is the
> scaffold; where they diverged — it is said separately and with a reason.

## 1. What is copied and what is written anew

| Layer | Where it comes from |
|------|----------------|
| Shared libraries | submodule `clacoto` — connected, not copied (`clacoto.md`) |
| **The panel's pages whole** | **submodule `dashboard` — connected, not copied** (§1.1) |
| Universal rules | a symlink to `.clacoto/core/docs` — not copied (§7) |
| The app's scaffold | a neighboring project's `main_uvicorn.py` — edited to your own routers |
| The folder layout | §2, repeated unchanged |
| Compose and Dockerfile | §4, the service names and ports change |
| The rights and roles catalog | **your own is written** — domain knowledge (§1.1) |
| **The domain** | **is written anew — that is what a new project is** |

The rule is simple: **if the code is not about the domain — it is already written.** Look it up in
`clacoto`, in `dashboard` and at the neighbors before writing.

### 1.1 ⚠⚠ Do NOT write the login, people, settings, seed and backups

They are no longer copied from a neighbor — they arrive by the `dashboard` submodule together
with their pages, handlers and storage. Measured on the latest installation:
**connecting takes ~40 lines in `main_uvicorn.py` and five routes** against
several hundred lines that were copied before.

| What `dashboard` gives | Ready-made |
|----------------------|---------|
| `panel_auth*` | login with a session and a token, route dependencies, three `/auth` points |
| `panel_user*` | the `/admin/user` page, the `/api/users` handlers, domain bans |
| `panel_setting_api` | the installation's values, the panel's time zone |
| `panel_seed_api`, `panel_backup_api` | table transfer and a database dump with pages |
| `panel_static`, `panel_template` | delivery and templates "your own directory first" |
| `panel_access`, `panel_store` | the **mechanism** of rights and storage |

The project writes exactly three things onto them:

1. **the rights catalog** — what rights exist and what a role includes (`PanelAccess`).
   ⚠⚠ It does not move into the shared layer under any conditions: `panel:work`,
   `install:manage` — names of someone else's domain;
2. **`base.html` with your own menu** — the shared page does `{% extends "base.html" %}`
   and takes **its** one, therefore your own menu does not stop it from being shared;
3. **what the scaffold asks for but does not have** — see §3.2. That is the main
   source of silent breakages on a new installation.

Your own people store (`PanelUserStore`) is needed only if the schema diverged from
the "role as a string in `user.role`" default.

⚠ Copying a neighbor's `.clacoto/tools/auth/` whole is not needed: there are adapter-doors to the
scaffold for their call count there. A new installation will suffice with `auth_access.py`
(the catalog) and a thin `auth.py` (short names) — see §3.1.

## 2. The folder layout

```
<project>/
    CLAUDE.md                    the agent's entry point: what the project is, where to look
    main_uvicorn.py              the app's assembly: middleware, routers, statics, migrations
    docker-compose.yml           services
    docker-compose.override.yml  local differences, does not go into git
    docker-compose.override.yml.dist   an override sample for a new developer
    pyproject.toml               dependencies and pytest settings
    deploy.sh                    laying out to prod

    .claude/
        docs/                    how this project is built
        docs-common/             universal rules (a copy, see §7)

    .clacoto/
        src/
            auth/                login, sessions, roles, passwords
            tools/data/mysql_/repository/    repositories over AbstractRepository
            uvicorn/routers/     HTTP points, one file per subsystem
            <domain>/            the domain logic — custom for every project
        worker/                  background handlers (if needed)

    data/
        uvicorn/template/        Jinja2 templates of SSR pages
        uvicorn/public/          statics: js, css, vendor
        seeds/                   SQL snapshots of data
        backups/                 database dumps
        logs/                    journals

    migrations/                  yoyo SQL migrations, the name — a time stamp
    scripts/                     one-off and service scripts
    docker/uvicorn/              dockerfile and requirements.txt
    tests/                       the integration suite
```

The `data/`, `logs/`, `backups/` folders hold **data, not code**: their paths are set by
variables (`DATA_DIR`, `LOG_DIR`) so that in the container and on the host they do not diverge.

## 3. The app's scaffold

`main_uvicorn.py` is assembled on one pattern — at two neighboring projects it matches
almost line by line, including the middleware function's name:

```python
middleware = [
    Middleware(SessionMiddleware, secret_key=config_get('SESSION_SECRET_KEY', '<project>-dev'),
               session_cookie='<project>_session'),
    Middleware(BaseHTTPMiddleware, dispatch=main_uvicorn_auth_middleware),
]
app = FastAPI(lifespan=lifespan, middleware=middleware)
```

### 3.1 Connecting the panel's scaffold — that is the whole "ready-made" layer

```python
# ⚠⚠ Templates and statics are searched in TWO directories: your own first, the shared one next.
#    Without `shared` a shared page is simply not found.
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

⚠⚠ **The pair of directories `(PUBLIC_DIR, SHARED_DIR)` is computed once and named by a
variable.** Static delivery and its version mark must look into the same
directories in the same order: should they diverge — the mark is computed by one file, while
another is served, and the ES module from `dashboard` gets stuck in the tab's cache forever
(`panel.md`, §11). Two identical `os.path.join`s in two calls hold this on
the editor's attention, and such pairs diverge silently.

⚠ The scaffold's routers are given by a **function**, not a module variable: two applications
in one process (that is how tests live) would get one object with routes
already hung on it.

⚠⚠ **The rights catalog and the storage are connected on the import of `.clacoto/tools/auth/auth.py`, not in
`lifespan`.** Dependencies like `auth_required` are also called by tests that do not
raise the application: connect the contract at start — in such runs rights remain
unregistered, that is **full for everyone**, and the refusal test will turn green, having
checked nothing.

### 3.2 ⚠⚠ What the scaffold asks of the project — and, not getting it, stays silent

The most expensive class of new-installation errors: a page serves `200`, draws
itself fully and **does not work**. Neither a refusal nor a journal entry.

| Page | What it expects | Not given — what you see |
|----------|-----------|---------------------|
| `/admin/user` | a `GET /role/list` handler → `{'result':[{'id','name'}]}` | the role choice is **empty**, a role cannot be assigned |
| `/admin/user` | the `email` key in the `/api/users` answer | the string **`undefined`** in the field |
| `/admin/seed` | `runtime_tables` as an argument | the work tables are marked for transfer |
| any | the project's `base.html` with a menu **and `groupMap`** | a section in the header is not highlighted |

⚠⚠ `email` **cannot be removed by your own copy of the template**: `user.js` writes into the field
without a `null` check, and removing the element drops opening the card entirely. It is simpler
to raise a column — `extra_fields=('email',)` plus your own storage.

⚠ Handlers the installation does not have (`/node/list`) a page asks softly and
swallows the refusal. That is by design, but it is also what hides a forgotten handler: **check by a frame and
the console, not by the response code**.

The required minimum:

1. **Sessions** — `SessionMiddleware` with a secret from `.env`; your own cookie name, otherwise projects
   on one domain erase each other's sessions.
2. **Authorization by one middleware** — `main_uvicorn_auth_middleware`: closes everything but
   a whitelist of paths (login, statics, health).
3. **Migrations at start** — `mysql_migration_up()` in `lifespan`, before raising the routers.
4. **A single error format** — a `RequestValidationError` handler, so the client gets
   the same contract (`api_rules.md`).
5. **Statics and templates** — `StaticFiles` + `Jinja2Templates`, pages render on
   the server (`frontend_rules.md`).

⚠️ **Bare JSON is not served into the browser.** The answer to an unauthorized request for a page — a redirect
to the login, not `{"detail": "Not authenticated"}`: a person sees a white screen with text and does not
understand what to do.

## 4. Containers

The minimal set of services shared by all projects:

| Service | Why |
|--------|-------|
| `<prefix>_uvicorn` | the application itself |
| `<prefix>_mysql` | the database |
| `<prefix>_phpmyadmin` | looking at the database by eye |
| `<prefix>_redis` | queues and cache — if there is background work |
| `<prefix>_caddy` | HTTPS outside — if the project looks into the internet itself |

**Service names with the project's prefix.** On a server projects live side by side, and `mysql` without
a prefix — that is a name collision and someone else's container at hand. Same with volumes.

The base image is one for all projects — `python:3.11-slim`. The shared dependency core:

```
fastapi uvicorn jinja2 python-multipart python-dotenv
aiomysql pymysql yoyo-migrations
bcrypt cryptography itsdangerous
httpx python-json-logger
```

Ports are published outside by **one** project — the one standing as the front. The rest go through
its reverse proxy: two Caddies on one host will fight over 80/443.

## 5. Settings

Three layers, the order matters (`env_config_rules.md`):

| File | What is in it | In git |
|------|-----------|-------|
| `.env` | the working values of the installation | **no** |
| `.env.local` | secrets and local differences | **no** |
| `.env.dist` | a sample: all keys, values empty | **yes** |

Checked in all three projects: `.gitignore` holds `.env`, `.env.local`, `.env.prod`, and
under version only `.env.dist`. Hence the rule: **raised a new variable — write it into
`.env.dist`**, otherwise only the one who goes to read the code will learn about it. Prod gets its `.env`
not from the repository (`deploy_rules.md`).

The variables every project has:

```bash
DATA_DIR=  LOG_DIR=      # where data and journals lie
MYSQL_HOST= MYSQL_PORT= MYSQL_PORT_HOST= MYSQL_USER= MYSQL_PASSWORD= MYSQL_DATABASE=
PHPMYADMIN_PORT=
SESSION_SECRET_KEY=      # your own per project
ADMIN_USERNAME= ADMIN_PASSWORD=
```

`MYSQL_PORT` is **container's** (3306), `MYSQL_PORT_HOST` — the one visible from the host. Mixing
them up is a classic: the app in the container walks by the inner one, scripts from the host by the outer one.

`APP_ENV` (`local` / `prod`) is raised when the first "only on prod" branch appears —
a prod stub, another address, a disabled run. While there are none, the variable is not needed: of
the three projects one has it.

A project that uses a neighboring one adds its address and token:

```bash
RHAPSODY_URL=            # the hub project's address
RHAPSODY_TOKEN=          # a service account's token with narrow rights
```

**The service account is narrow.** Not an admin: a neighbor gets a role exactly under what it
calls (`auth_rules.md`).

## 6. The database and migrations

- The schema and data — **only by migrations** yoyo (`database_rules.md`), applied at
  application start.
- The file name — a time stamp with seconds: `date +%Y%m%d%H%M%S`, then a short description.
  Two files on one stamp yoyo will apply in an undefined order.
  ⚠️ Sequential numbering (`0001.sql`, `0002.sql`) remained in one of the projects
  historically and **does not do for a new one**: work on a project goes on in parallel, two branches
  will take one number, and the conflict will reveal itself only at the merge. A time stamp diverges by itself.
- The initial schema — one file `<stamp>_initial_schema.sql`, then only edits on top.
- Every migration is **idempotent**: `ADD COLUMN IF NOT EXISTS` MySQL cannot do, therefore
  through `information_schema` + `PREPARE`, and an `UPDATE` guards itself by a flag "already
  applied".
- Data for development — `data/seeds/`, a snapshot separate from the schema (`backup_rules.md`).

## 7. Documentation

```
.claude/docs-common ->   a symlink to ../.clacoto/core/docs — shared rules, one source
.claude/docs/            how this project is built
CLAUDE.md                the entry point: what the project is, key files, the docs index
```

The shared rules are **not copied** but connected together with the submodule:

```bash
ln -s ../.clacoto/core/docs .claude/docs-common
```

`CLAUDE.md` is built the same way: a project overview → how to run → key files → an index of
`docs/` and `docs-common/`. The agent reads it first, therefore the index is not decoration: without it
it searches by grep and finds the wrong thing.

That was not always so, and the reason for the move is exactly this: while the folder was copied, copies
diverged. Live, `code_rules.md` drove apart between projects by 67 lines — an edit was made
in one and not carried over. Now the source is one, and an edit arrives as a submodule update.

⚠️ **An edit through the symlink — an edit of the shared repository.** A file opened as
`.claude/docs-common/code_rules.md` physically lies in `clacoto`: the commit goes there, and
every project will see the change. Project specifics have no place here.

## 8. Deploy

The scheme is one for all projects: **archive → ssh → image build → raise → check**
(`deploy_rules.md`). In a neighboring project's `deploy.sh` it is already written — it is taken from there,
names and addresses are changed.

What matters not to lose when copying:

- **`.env` does not ride** in the archive: prod has its own, and overwriting will erase prod secrets.
- Not to drag `.git`, `logs`, `backups`, `node_modules` — the archive inflates by an order.
- The image is built **before** stopping the containers: the build fails more often than the raise, and
  it must fail on a working project.
- After the raise — a live check, not "the command ran": the page's response code.

A project under a shared reverse proxy does not publish its ports outside — it gets a name on
a neighbor's domain.

## 9. A setup checklist

The order was checked on a live setup: from an empty folder to a working panel with
people, settings, seed and backups pages — about an hour.

1. The repository and **two** submodules:
   ```bash
   git init -b master
   git submodule add <url>/clacoto .clacoto/core
   git submodule add <url>/dashboard dashboard
   ln -s ../.clacoto/core/docs .claude/docs-common
   ```
   ⚠ A symlink, not a copy: copies diverge, checked.
2. Lay out the folders per §2; raise empty `data/*` with a `.gitkeep`.
3. Copy from a neighbor and rename: `docker/uvicorn/`, `docker-compose*.yml`,
   `main_uvicorn.py`, `pyproject.toml`. **Replace the project's name everywhere**: compose
   services, volumes, the session cookie, `SESSION_SECRET_KEY`.
4. Write `.env` and `.env.dist`; passwords — into `.env.local` (it is in `.gitignore`).
   ⚠⚠ **Ports — in `.env`, not in `.env.local`**: the `${...}` substitution is done by docker,
   and it does not read `.env.local` at all. Look at free ports in advance:
   `ss -ltn | awk '{print $4}' | grep -oE '[0-9]+$' | sort -nu`.
5. The rights catalog: `.clacoto/tools/auth/auth_access.py` (`PanelAccess`) and a thin `auth.py`
   (§1.1, §3.1). The storage — only if the schema diverged from the default.
6. The first migration `<stamp>_initial_schema.sql`: `user`, `user_access_token`,
   `setting`. ⚠⚠ `token` — `VARCHAR(64)`: the value is 43 characters, a narrower column cuts it
   **silently** (`panel.md`, §3).
7. Connect the panel's scaffold and your own page routes (§3.1), not forgetting §3.2.
8. Raise it and **log in by eye**: `docker compose up -d`, the login page,
   an account from the seed, every scaffold page.
9. **`.venv` on the host** — without it neither the suite nor the inspection tools run:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r docker/uvicorn/requirements.txt -r requirements-dev.txt
   ```
   ⚠ The system python is closed to installing (PEP 668), and the project's packages are not needed in it.
10. The suite: `pyproject.toml` with `pythonpath = [".", ".clacoto", ".clacoto/core"]`, `tests/conftest.py`
    on the shared harness (`tests_panel.md`). ⚠⚠ The order of lines in it is critical — §10.
11. `CLAUDE.md` and `.claude/docs/`: an overview, running, key files, the docs index.
12. If the project walks to a neighbor — raise a service account there with a narrow role and
    put its token into your `.env.local`.

## 10. ⚠⚠ `conftest.py`: three lines whose order decides everything

The suite walks by HTTP into a raised panel, and two things are read **at the module
level**, that is at the very first import of anything:

```python
from config.config import config_get          # ← FIRST: it is what reads `.env`

CONFTEST_DB_PORT = config_get('MYSQL_PORT_HOST', '')
CONFTEST_PORT = config_get('UVICORN_PORT', '')
if not CONFTEST_DB_PORT or not CONFTEST_PORT:
    raise RuntimeError('no MYSQL_PORT_HOST/UVICORN_PORT: the suite needs `.env`')

from tests_.tests_db import tests_db_reachable
tests_db_reachable(CONFTEST_DB_PORT)                                    # the database's address
os.environ.setdefault('BASE_URL', f'http://localhost:{CONFTEST_PORT}')  # the panel's address
```

⚠⚠ **`config_get` is imported first, and this is not a matter of taste.** On import
it reads `.env`; without it `os.getenv('MYSQL_PORT_HOST')` on a clean shell is
**empty** — nobody gives the environment to the suite (compose lays the config into the container,
not to the host). Caught by experience: the port was taken from a fallback number in the code and matched
`.env` by accident, and change it in `.env` — the suite silently walked to the old address.

⚠⚠ **`BASE_URL` is required.** The harness's default is `http://localhost:8000`, that
is the port **inside** the container, which is not visible from the host.

⚠ **The ports must have no fallback values**: their only address is `.env`,
a second number in the code is "one value in two places". Empty — fall with words.

⚠ The network watcher must be made **to allow your own panel**: `http_mock_guard`'s default is
an empty list, that is "nowhere", and without the allowance it drops every test at the very first
request.

## Rakes

1. **Service names without the project's prefix** — on a shared server they will collide with others'
2. **A shared session secret or a shared cookie name** — projects on one domain knock each
   other out of the session
3. **Two reverse proxies on one host** — a fight over 80/443; outside looks one
4. **`.env` rode out in the deploy** — prod secrets are overwritten, and this is learned by the
   fallen integrations
5. **`MYSQL_PORT` confused with `MYSQL_PORT_HOST`** — the app in the container does not see the database
   or scripts from the host do not see it
6. **`docs-common` raised as a copy, not a symlink** — copies diverge, checked
7. **Copying `clacoto` instead of a submodule** — edits stop reaching the neighbors
8. **Your own implementation of what exists in `clacoto`** — a second road that will diverge
   from the first at the very first edit
9. **Login and people written by hand** — they are ready in `dashboard` (§1.1); hundreds
   of copied lines that will diverge at the very first scaffold edit
10. **`dashboard` put into `PYTHONPATH`** — its `src/` merges with the project's `.clacoto/tools/`
     into one namespace package, and a file with a matching name silently overrides someone else's.
     The import goes **from the project's root**: `from dashboard.src.panel… import …`
11. **The scaffold is connected, but §3.2 forgotten** — a page serves `200`, draws and does not
     work: an empty role choice, `undefined` in the field. Neither an error nor a journal
12. **`.main-wrapper` taken as an ordinary page's wrapper** — in the shared `common.css`
     it is `display: flex; height: 95%`, a two-panel page's container: the title
     and the content stand in a row and stretch over the whole screen
13. **Your own static file's name matched the shared one** — the project wins, and a shared
     page silently gets someone else's script. Compare before moving:
     `ls dashboard/css/<name>.css dashboard/js/<name>.js`
14. **`.venv` not raised** — the inspection tools fall with `ModuleNotFoundError: httpx`,
     and this looks like a broken layer, not like an environment that was not raised
15. **Checked by a response code, not by a frame** — `200 OK` says nothing about what
     a person saw; half of the page breakages are silent both in the console and in the journal

### ⚠ `docker compose up` falls with `all predefined address pools have been fully subnetted`

Not a project breakage: the machine ran out of docker addresses. A daemon without a `daemon.json`
hands out networks from `172.17.0.0/12` by /16s (fifteen of them) and from `192.168.0.0/16`
in pieces — where three dozen projects live nearby, none are left free.

Expanding `default-address-pools` cannot be done cheaply: the pools are re-read by a **full daemon
restart**, that is a downtime of all the machine's containers, including others'.

It is cured by an explicit network address, and **in a local overlay**, not in the prod file — that is
a property of the machine, and on prod the pools are free:

```yaml
networks:
  <project>-net:
    ipam:
      config:
        - subnet: 172.28.0.0/24
```

⚠ The `10.x` range is taken not at random: docker's pools do not touch it at all. Check
that it is free — `ip route`; `192.168.0.0/16` is often the machine's real network, and
seizing its addresses will leave the host without the internet.

## What to read nearby

| Question | File |
|--------|------|
| What already exists in the shared layer | `clacoto.md` |
| **How the panel's skeleton is built: contracts, seed, bans** | **`panel.md`** |
| **What lies in the pages' scaffold and on what rights** | **`dashboard/README.md`** (in the submodule itself) |
| **The suite's harness: clients, watchers, cleanup** | **`tests_panel.md`** |
| Where to write: a library or a tool | `tool_rules.md`, §1 |
| Naming, splitting files | `code_rules.md` |
| The contract of answers and errors | `api_rules.md` |
| Sessions, roles, rights | `auth_rules.md` |
| Migrations, DDL, idempotency | `database_rules.md` |
| Seed against backup | `backup_rules.md` |
| The `.env` layers, secrets | `env_config_rules.md` |
| SSR pages, dependencies locally | `frontend_rules.md` |
| The layout order, rollback | `deploy_rules.md` |
| The test suite and the account | `testing_rules.md` |
| The format of the documentation itself | `docs_rules.md` |