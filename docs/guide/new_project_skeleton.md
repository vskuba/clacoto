# New project skeleton — the panel comes ready; the project adds the catalog and the menu

> Sign-in, people, settings, seed, and backups are in the `dashboard` submodule. The project writes
> only the permissions catalog, its own `base.html` menu, and the values the skeleton asks for.
> Missing one of those does not raise an error: the page serves `200` and quietly does not work.

Search: connect the panel skeleton, dashboard submodule pages, permissions catalog PanelAccess, what the skeleton asks the project, base.html menu

## 1. What the panel gives

| Module in `dashboard/src/panel/` | Ready |
|----------------------------------|-------|
| `panel_auth*` | sign-in by session and token, route dependencies, the `/auth` points |
| `panel_user*` | the `/admin/user` page, `/api/users`, domain restrictions |
| `panel_setting_api` | installation values and the panel's time zone |
| `panel_seed_api`, `panel_backup_api` | table transfers and database dump with pages |
| `panel_static`, `panel_template` | static serving and templates with "own directory first" |
| `panel_access`, `panel_store` | the mechanism of permissions and storage |

The project writes exactly three things toward them:

1. **The permissions catalog** — which permissions exist and what a role contains
   (`PanelAccess`), in `.clacoto/tools/auth_/auth_access.py`. It never travels to the shared
   layer: `panel:work`, `install:manage` are names of a foreign domain.
2. **`base.html` with the project's menu** — the shared page does `{% extends "base.html" %}` and
   takes the project's file, so the menu does not stop the page from being shared.
3. **The values the skeleton asks for but does not have** — section 3 below; this is the main
   source of quiet breakage on a new installation.

Custom people storage (`PanelUserStore`) is needed only when the schema diverged from the default
"role as a string in `user.role`". Do not copy a neighbor's `auth_` folder wholesale: the
permissions catalog and a thin `auth.py` with the short names are enough. The panel contract and
its files live in the `dashboard` submodule.

## 2. Steps — connect the panel

1. Import the routers and helpers from `dashboard.src.panel.panel_*`; the panel code lives in the
   submodule, not in the project's tool namespace.
2. Compute the `(PUBLIC_DIR, SHARED_DIR)` pair once and pass the same names to static serving and
   the version stamp. If the two lists diverge, the stamp is computed over one file while another
   is served, and the shared ES module sticks in the browser cache.
3. Wire templates and static, then include the routers:
   ```python
   # Templates and static are searched in two directories: yours first, shared after.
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
4. Hand the routers over as functions, not module-level objects: two applications in one test
   process would otherwise share routes already attached.
5. Connect the permissions catalog and storage at the import of `.clacoto/tools/auth_/auth.py`,
   not in `lifespan`. Tests call `auth_required` without raising the application; if the agreement
   is connected only at startup, permissions are uncreated, which means "full for everyone", and a
   negative test turns green without checking anything.

## 3. What the skeleton asks — and stays silent about

| Page | What it expects | When missing |
|------|-----------------|--------------|
| `/admin/user` | `GET /role/list` returning `{'result': [{'id', 'name'}]}` | the role choice is empty; no role can be assigned |
| `/admin/user` | the `email` key in the `/api/users` response | the field shows the string `undefined` |
| `/admin/seed` | `runtime_tables` as an argument | the working tables are not marked for transfer |
| any | the project's `base.html` with a menu and `groupMap` | the section in the header is not highlighted |

Do not remove `email` from the project's template: `user.js` writes into the field without a
`null` check, and removing the element drops the whole card opening. Add the column instead:
`extra_fields=('email',)` plus the project's storage. Endpoints an installation does not have are
asked gently and the failure is swallowed; that is by design, but it also hides a forgotten
endpoint. Check by the frame and the console, not by the response code.

## 4. The mandatory minimum

1. **Sessions** — `SessionMiddleware` with a secret from `.env` and the project's own cookie name;
   projects on one domain otherwise erase each other's sessions.
2. **Authorization by one middleware** — `main_uvicorn_auth_middleware` closes everything except
   the whitelist of paths (login, static, health).
3. **Migrations at startup** — `mysql_migration_up()` in `lifespan`, before the routers come up.
4. **A unified error format** — the `RequestValidationError` handler, so the client gets the same
   contract (`../rule/api.md`).
5. **Static and templates** — `StaticFiles` + `Jinja2Templates`; pages are rendered on the server
   (`../rule/frontend.md`).

Do not serve bare JSON to the browser for an unauthorized page: redirect to sign-in. A person
seeing `{"detail": "Not authenticated"}` sees a white screen and does not know what to do.

## 5. Check

Open the sign-in page and every panel page in a browser. The role choice is non-empty, the email
field is present, the seed page lists the working tables, and the header highlights the current
section. Check the console as well as the HTTP status.

## 6. If it fails

- **`.main-wrapper` is not an ordinary page wrapper.** In the shared `common.css` it is a
  two-panel container with `display: flex; height: 95%`; using it for an ordinary page puts the
  heading and content in a row and stretches them over the screen.
- **A project static file can shadow a shared one.** The project wins, and a shared page silently
  gets the project's script. Check `dashboard/css/<name>.css` and `dashboard/js/<name>.js` before
  naming a file.
- **Do not put `dashboard` on `PYTHONPATH`.** Its `src/` merges with the project's tool namespace
  and a matching file silently shadows another. Import from the project root:
  `from dashboard.src.panel.panel_auth import ...`.
- **Do not write sign-in or people by hand.** They are in `dashboard`; a copy diverges at its
  first edit.
- **A `200` response is not proof.** A missing role endpoint, email field, or menu produces a
  page that draws but does not work.
