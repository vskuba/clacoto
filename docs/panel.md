# The panel's skeleton (`dashboard/src/panel/`)

⚠⚠ **The code moved: `.clacoto/core/panel_/` → `dashboard/src/panel/`.** A panel's
page and its Python are one subject, and they live together, in the submodule of shared
pages. What stays here is the description of how it is built: it is about the rules, not about the path.
The import became `from dashboard.src.panel.panel_auth import ...`; **the function and
constant names did not change**.

> Login, rights, people and tokens — the same at every panel. What to count as a right and
> where to keep the accounts is decided by the project; the skeleton sets the interface and the rules.

## 0. The border: the mechanism here, the catalog there

The panels of three projects did the same thing three ways. At two of them it matched almost
file by file — `users.py` byte by byte —, and both could exactly `is_admin`. At the third
there was a full RBAC: rights as strings, roles in a table, a field policy. They took
the **rich** variant and split it in two.

| | Where | Why |
|---|---|---|
| the rights check, the rules about people, the `/api/users` points | the layer | identical for everyone |
| **what rights exist** (`workflow:view`, `profile:edit`) | the project | domain knowledge, `tool_rules.md` §1 |
| **what a role includes** | the project | its business, who gets what |
| **where the accounts and roles lie** | the project | at one it is a column, at another a table |

⚠⚠ The rights catalog does not move into the layer **under any conditions**: `workflow:*`,
`agent:*`, `profile:*` — those are names of foreign domains, and a module with them
stops being portable. But the reverse is wrong too: leaving everyone their own
rights check means getting what there was — at one there are rights, at the other two
`is_admin` and nothing more.

| File | What |
|------|-----|
| `panel_access.py` | **the access contract**: what rights exist, what a role includes, the field policy |
| `panel_store.py` | **the storage contract**: where the accounts, roles and tokens lie |
| `panel_auth.py` | login by a session or a token, route dependencies |
| `panel_user.py` | the rules of creating, editing and seeding the first two |
| `panel_auth_api.py` | the `/auth` points: login, logout, "who am I" |
| `panel_user_api.py` | the `/api/users` points |
| `panel_setting_api.py` | the `/api/setting` points + the panel's time zone |
| `panel_backup_api.py` | the `/api/backup` points: a snapshot of the whole database |
| `panel_seed_api.py` | the `/api/seed` points: the chosen tables on top of a live database |
| `panel_static.py` | `/static` delivery with a mandatory recheck at the server |
| `panel_file.py` | shared by the last two: a directory in `data/`, a name check, a list |

## 1. ⚠ A right, not a role's name

A point declares **what one must be able to do**, not **who to be**:

```python
@router.delete('/{id}')
async def drop(id: int, user = Depends(panel_auth_need('workflow:delete'))):
```

A `role == 'admin'` comparison cuts off any other full-rights role: a QA
account got a 403, having on paper all the rights. Therefore **a role's
fullness is the match of its rights set with the catalog**, not the name.

`panel_auth_admin_required` stays for what rights cannot be picked for: seed,
backups, the database's web face. That is not a domain operation, and raising
`install:backup` for it would mean naming a right the question "are you full-rights".

## 2. The access contract — `PanelAccess`

Three questions the project must answer:

```python
class OurAccess(PanelAccess):
    def permissions_all(self):        return frozenset(Permission)
    def permissions_of(self, role):   return ROLE_PERMISSIONS.get(role, DEFAULT)
    def roles_all(self):              return None   # roles are raised on the go

panel_access_use(OurAccess())
```

⚠ **The answers must be cheap.** `permissions_of` is called on every request, and a
page polls the handlers in batches. The roles' layout is kept in memory and updated
for its own reason. The methods are synchronous because of this: an asynchronous signature would
invite going to the database right here.

⚠ `roles_all()` returns `None` if roles are raised on the go. A closed list —
protection from a typo (`admn` would raise an account that can do nothing but
would look working); refusing it, the project takes the check onto itself.

⚠ An unfamiliar role is **not an error** but an ordinary outcome: a role could have been
raised and had no rights written for it. One must answer such a one with the smallest set.

⚠⚠ Did not connect the contract at all — the skeleton works in the "rights not raised" mode:
the full set for everyone. That is the default, not a hole: a panel without a catalog behaves
like a panel without rights, that is like before their appearance. The reverse choice would have been
the hole — an empty set would have locked the administrator outside their own installation.

## 3. The storage contract — `PanelUserStore`

Where the accounts, roles and tokens lie is a question of the project's logic. The interface is one.

The `PanelUserStoreColumn` default covers the simple case: a role as a string in
`user.role`. A project with such a schema needs to write nothing.

```sql
user              id, username, password_hash, role, created_at
user_access_token id, user_id, token, note, created_at  -- FK, ON DELETE CASCADE
```

⚠⚠ **`token` must hold 43 characters** (`VARCHAR(64)` with a margin). The token is given by
`auth_token_new()` — `secrets.token_urlsafe(32)`, that is 43 characters, not 36 like
uuid4's. A column narrower than 43 breaks **silently**: MySQL in non-strict mode will trim,
the handler will return the full value, the database will hold a trimmed one, and the issued token will not
work once. There will be no line about this anywhere — a person will get a 401 and go
looking for the error in the headers. Caught on a live installation where the column had stayed
`char(36)` since the uuid4 times.

⚠ `note` is required too: without it the list of active keys looks like "three
tokens of six characters", and revoking someone else's without revoking your own is impossible.

A project with roles in a table implements its own:

```python
class RoleTableStore(PanelUserStoreColumn):
    async def get(self, user_id):
        # ... LEFT JOIN role r ON r.id = u.role_id, give r.name as `role`
    async def create(self, username, password_hash, role):
        # ... translate the role's name back into role_id

panel_store_use(RoleTableStore())
```

⚠⚠ **Why the contract is on methods, not on substitutable queries.** The first attempt
substituted the storage with SQL lines. That expresses **reading**, but not writing:
a project with `role_id` needs not only to fetch a role's name through a `JOIN`, but to
translate the name back into a number when creating. Half of the contract would have been
expressible, half not — and the second project would still have written its own.

⚠ Every method returns `role` **by name**, not by number: the access contract
handles the rights, and it knows the roles by names.

### ⚠⚠ The project's columns — through `extra`, and only by a list

A project's people table sometimes has its own: email, language, links to nodes. The skeleton
does not know about them and must not, but they must not be lost either — otherwise a page
that saved a person would erase half of their card.

Therefore `create`/`update` have an `extra` argument, and the router takes it from the request
body **by a closed list of names**:

```python
panel_user_api_router(extra_fields=('email', 'node_ids'))
```

A list, not a pass-through: let the body through, and a page would append any
column of the table — including the one that sets the role bypassing the role
check. What to do with `extra` is decided by the storage: the default does nothing, because
a simple schema has no such columns.

⚠ `ON DELETE CASCADE` on the tokens is mandatory: a key issued to a script must not
outlive the person it belonged to.

## 4. ⚠ The field policy

A role can see an entity but not all of its fields. The mechanism is in the access contract,
the data — at the project:

```python
def fields_allowed(self, entity, action, role):
    if self.is_full(role):   return PANEL_ACCESS_ALL_FIELDS
    return POLICY.get(entity, {}).get(action, {}).get(role, ...)
```

⚠ A surplus field on write **is dropped silently**, not answered with a refusal: a form
sends itself whole, and a person the field was shown grayed out for is not guilty that it
rode off. A refusal at every such field would make the page non-working.

⚠ `PANEL_ACCESS_ALL_FIELDS` — a separate value, not a full list of names:
the fields' composition changes together with the schema, and "all" must mean "all the current ones".

## 5. Connecting

```python
panel_access_use(OurAccess())          # what rights and roles
panel_store_use(OurStore())            # where the people lie  (can be omitted)

app.include_router(panel_auth_api_router())
app.include_router(panel_user_api_router(view='user:view', manage='user:update'))

await panel_user_seed_admin()
await panel_user_seed_operator()
```

⚠ The router is given by a **function**: were it a module variable, two applications in
one process (and that is how tests live) would get one object with routes
already hung on it.

⚠ The rights' names at the router are arguments, not hardcoded: the skeleton has no right to invent
names in someone else's catalog. Omitted — the points are open to the full-rights, that is they
behave like before rights appeared.

## 6. ⚠ The seed: two conditions, and they are different

| Whom | When raised | Why so |
|------|-----------------|------------|
| `ADMIN_USERNAME` | the table is **empty** | "the first user": an empty table is the sign of a fresh installation, and on a live one raising a second admin by an environment variable is not allowed |
| `OPERATOR_USERNAME` | there is no such **login** | the second role usually appears after the panel, and the "table is empty" condition would have never let it be raised |

⚠ Neither is "create or update": a password edit in `.env` would silently change it
on a live account, and a forgotten `change-me` in the sample would return after every
restart.

## 7. ⚠ The domain bans close the no-exit states

Each closes a state **with no exit through the panel**:

- **a role to yourself** — demoting yourself, the administrator loses access to this very
  page, and nobody can return the role to them;
- **deleting yourself** — a person is left without an account in the middle of a session;
- **the last full-rights one** — the panel would be left without an owner.

⚠⚠ The last one is counted **by the rights set**, not by the role's name, and a query cannot
do it: fullness is a property of the catalog, not of a column. Therefore the roles are iterated in
memory; a panel has units of accounts, and the check is called only at a role edit and a
deletion.

The third ban is unreachable today: the only way to it is editing yourself,
and that is cut off earlier. It is left as insurance: the "about yourself" rules
will still change.

## 8. ⚠ Little things that would have cost dearly

- **The role from the cookie, not from the database.** The dependency hangs on every point, and a page
  polls them in batches every fifteen seconds. The price: a role change rides after a re-login, but not later. A token's role is always fresh — it is read on
  every request.
- **A role "unclear what" = empty.** Neither `admin` nor `operator`: an empty one has
  no rights by any catalog, that is an unknown one gets the least.
- **The hash is compared always**, even when there is no login: a fast refusal would give away
  which logins exist.
- **403, not 404** at a lack of a right: the page exists, a person sees it at a
  colleague's. "You may not" is clearer than "there is no such".
- **The token is visible once** — in the answer to its issuance. In the list only a tail of six
  characters: enough to tell your key from someone else's, not enough to use it.
- **`panel_auth_need` requires all the listed rights**, not any of them:
  a point that has enough of one of two is usually actually two points.

## 9. ⚠⚠ A backup and a seed are different things, and confusing them is expensive

| | Backup | Seed |
|---|---|---|
| what | the **whole** database | the **chosen** tables |
| how it lays | a full **overwrite** | `INSERT IGNORE` on top of a live one |
| why | an accident | transferring what was raised by hand |

Therefore the pages are different, and the routers are different, although the work with files at them is one —
it is exactly what is moved out into `panel_file.py`.

⚠ The file name's check lives **there too, one copy**, and this is not saving lines:
the name comes from the request and rides into a filesystem path. Two copies of the check
will diverge on the day one is edited, and a missed `../` there — reading
someone else's file.

⚠ The seed's only domain knowledge is `runtime_tables`: what tables the installation's
work itself collects, not a person. It comes as an argument: the skeleton has no right to guess
what is working at the project.

⚠ At a backup **the last file cannot be deleted**. "Cleaned the old stuff" and "left without a
single copy" look identical exactly until the day a copy is needed. At a
seed there is no such ban: that is an unload, not the only copy of data.

## 10. ⚠ Login: three points, and there must be no copies of them

`/auth/login`, `/auth/logout`, `/auth/me` — fifty lines that at three
panels had been written three times. The third copy by this moment had lost half of the
rules: its own query instead of `panel_auth_user_check`, its own rule about the first
user (it already exists in the storage) and **an instant refusal at an unknown
login** — that is, logins can be enumerated by response time.

⚠⚠ The hash is compared **always**, even when there is no login in the database. That is not
reinsurance: without it "no such user" answers noticeably faster than
"wrong password", and name enumeration becomes possible without a single attempt
to pick a password.

⚠ The name `/auth` is fixed: the session's liveness probe in the suite's wrapper
(`tests_panel.md`) and the panel's client for one-off checks look at it.

⚠ For a project that writes the login into its own event feed — the `on_login`
argument: the skeleton does not know about feeds.

### ⚠⚠⚠ The barrier against picking: `panel_auth_throttle.py`

Raised 24.10.2026 by a measurement, not by a fear: twelve wrong passwords
in a row gave twelve `401`s, the response time did not grow. The only brake
was `bcrypt` (~250 ms), and it is bypassed by parallelism — seven million attempts
a day, that is a dictionary of ten thousand passwords in two minutes.

Every failure doubles the pause: 1, 2, 4, 8 … 15 minutes the ceiling — about a hundred
attempts a day per login. Measured on a live installation: 2, 2, 5, 8, 16, 33 s.

Three rules whose violation zeroes the barrier:

1. **Ask BEFORE `panel_auth_user_check`.** `bcrypt` is the most expensive part of
   the login; check the barrier after it, and the pickling would still burn the processor just
   the same.
2. **An instant refusal (`429` + `Retry-After`), not a sleep.** A sleeping request
   occupies a worker, and the barrier itself would become a way to bring the server down.
3. **All login doors call one counter.** A project sometimes has its own point next to
   the skeleton's; let it raise its own counter — the pickling would go through it.

⚠⚠ There are two counters: by login (0 free attempts, the ceiling 15 min) and by address
(5 free, the ceiling 5 min). It holds the stricter of the two — otherwise changing an address
would lift the ban, and the pickling would go from ten machines into ten independent
counters.

⚠ A successful login resets both. The owner of a working account can thereby
zero their address counter — accepted deliberately: **someone else's** login's counter cannot
be reset that way, and it is the main barrier.

### ⚠⚠⚠ What the consumer must do — otherwise the barrier will lock everyone up

**Run the server with `--proxy-headers`.** Behind a reverse proxy,
`request.client.host` carries the proxy's address, the same one for all requests:
the counter by address becomes shared across the installation, and the very first pickling closes the login
**for everyone at once**.

```
uvicorn … --proxy-headers --forwarded-allow-ips 127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16
```

⚠⚠ The list of private networks, not your docker subnet. The stack's network is declared
simply as `driver: bridge`, and docker gives it a subnet — **a different one on different installations**
(measured: on the developer's machine `192.0.2.0/24`, on prod
`198.51.100.0/24`). A hardcoded line would have worked at the developer's and silently broken
prod, and broken it toward "lock everyone up".

⚠ Setting `*` is not allowed: the slot's port is usually forwarded onto the host, and `X-Forwarded-For`
is forged by a line in the request — the barrier would be bypassed, and anyone
could be put under the ban. Who to trust is decided by the **server** via `--forwarded-allow-ips`;
parsing the header by hand in the barrier's code would have been the same hole.

⚠ The run cannot be fixed — the setting `auth_throttle_ip_enabled = 0`: the counter by
login works even without an address.

**Lay out the schema with your own migration** — the reference `schema/auth_attempt.sql`. The table
holds a row per subject, not a journal of attempts: a pickling of a million attempts
leaves two rows.

⚠⚠ The barrier makes the suite fragile, and this must be treated in the wrapper, not in the cases.
The counter goes by login, and any test that misses under the test account
leaves it under `429` for all the following ones. Bought with a fallen run: three files
passed separately and knocked each other down together, and the always-lately-launched one
looked guilty. The treatment — a fixture that removes the counter before every case.

### ⚠⚠ `dashboard` — a private repository (since 24.10.2026)

The submodule is closed, and that changes life for everyone pulling it.

| Road | With what to fetch |
|---|---|
| CI (`actions/checkout` with `submodules`) | a read-only deploy key in the secret `DASHBOARD_DEPLOY_KEY` |
| a server pulling submodules itself | the same key, arrived through ssh-action's `envs:` |
| a server receiving code by `scp` | nothing: the submodules arrive there already assembled |
| a developer's machine | a personal GitHub account |

⚠⚠⚠ The `GITHUB_TOKEN` with which checkout pulls submodules works **only for its own
repository** — to a private submodule it helps with nothing. Without a key the
lay-out falls at `Permission denied` exactly where it worked silently before.

⚠ The address substitution at ssh is **targeted**, only for `dashboard`:

```
git config --global url."git@github.com:acme/dashboard".insteadOf \
                       "https://github.com/acme/dashboard"
```

A general substitution of `https://github.com/` would have taken onto ssh the project's repository
itself, and the public `clacoto`, which ssh is not needed for at all.

⚠ The key — `dashboard`'s own deploy key, one for all projects, and **read-only**:
stolen from a runner, it gives neither writing nor access to anything else.

⚠⚠ Checking access with a local `git ls-remote` is useless: the credential
helper will substitute the owner's personal token, and the closed repository will answer like an open one.
An honest probe — without the helper:
`git -c credential.helper= ls-remote https://github.com/acme/dashboard.git`.

## 11. ⚠ Statics: the delivery is shared, the files — the project's

`panel_static_files(path)` instead of your own `StaticFiles` subclass. It was written
in three projects three times, under three names, and set the same header.

⚠⚠ `Cache-Control: no-cache` is mandatory. Starlette gives `ETag` and
`Last-Modified`, but **not** `Cache-Control`, and without it the browser caches
heuristically — by the file's age. A page loads new HTML with an old
ES-module and falls "does not export timeFull", although on the server the export is there. The browser additionally
keeps modules in the tab's memory: an ordinary refresh does not help.

`no-cache` — "recheck before use", not "do not cache": almost always a 304 comes without a body.

⚠⚠ **The CSS and JS files themselves do not move into `.clacoto/core`** — it is a submodule for Python
scripts, there is not one markup file in it. The shared statics live in their own
repository (`dashboard`), which the project connects next door:

```
<project>/
  .clacoto/core/   ← the layer's Python scripts
  dashboard/       ← statics, templates, the skeleton
```

Here — only the wrapper: `panel_static_files(own, shared='dashboard')` looks for a file
**at the project first, then in the shared one**.

⚠⚠ The order of directories is the contract: your own first. That is the only way to depart from
the shared look without breaking the others. A live example — `common.css`: it matches at two
panels and lies in the shared one, and at the third it is its own, and it sees its own.

⚠ The search through two directories, not a second path `/static/shared`: a second path
would have meant editing every page connecting these files — `notification.js`
is called by 35 pages in one single project.

⚠ What moves into `dashboard`: a file that **already matches** by checksum at two projects
and must change further at both at once. Right now that is 347
lines out of ~106,000 of the whole front end — the rules and the measurement in its `README.md`.

### ⚠⚠ The version mark is computed by the same directories

`panel_static_url('js/x.js', own, shared)` gives `/static/js/x.js?v=1756800000` —
the file's edit time. Without a mark `no-cache` does not save: an ES-module **already
loaded into the tab** is not re-requested at all, the page takes it from
memory, and an ordinary refresh does not help. That is how it was — new HTML with an old
module and "does not export timeFull" with a live export.

The order of directories here must match the delivery's order. Should they
diverge — the mark would be computed by one file, and a different one would be served; a shared
file would have no mark at all, and a module from `dashboard` would get stuck in the tab's cache
forever. Caught by the suite right after statics moved into the submodule, not on prod.