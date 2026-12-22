# The panel skeleton (`dashboard/src/panel/`)

⚠⚠ **The code has moved: `.clacoto/core/panel_/` → `dashboard/src/panel/`.** The
panel page and its Python are one subject, and they live together, in the
submodule of shared pages. What stays here is the description of the device: it is
about the rules, not the path. The import became `from dashboard.src.panel.panel_auth
import ...`; **the function and constant names did not change**.

> Sign-in, permissions, people, and tokens are the same for all panels. What counts
> as a permission and where to keep the accounts is decided by the project; the
> skeleton sets the interface and the rules.

## 0. The boundary: the mechanism here, the catalog there

The panels of three projects did the same thing three ways. Two matched almost file
for file — `users.py` byte for byte, — and both could do exactly `is_admin`. The
third had a full-fledged RBAC: permissions as strings, roles in a table, a field
policy. We took the **rich** variant and split it in two.

| | Where | Why |
|---|---|---|
| permission checking, the rules about people, the `/api/users` points | the layer | they are the same for everyone |
| **what permissions exist** (`workflow:view`, `profile:edit`) | the project | domain knowledge, `rule/llm_tool.md` §1 |
| **what goes into a role** | the project | its business, who gets what |
| **where the accounts and roles live** | the project | one has a column, another a table |

⚠⚠ The permissions catalog does not travel to the layer **under any conditions**:
`workflow:*`, `agent:*`, `profile:*` are names of foreign domain areas, and a module
with them stops being portable. But the reverse is also wrong: leaving everyone their
own permission checking means getting what was — one with permissions, two others with
`is_admin` and nothing more.

| File | What |
|------|-----|
| `panel_access.py` | **the access contract**: what permissions exist, what goes into a role, the field policy |
| `panel_store.py` | **the storage contract**: where the accounts, roles, and tokens live |
| `panel_auth.py` | sign-in by session or token, route dependencies |
| `panel_user.py` | the rules for creating, editing, and seeding the first two |
| `panel_auth_api.py` | the `/auth` points: sign-in, sign-out, "who am I" |
| `panel_user_api.py` | the `/api/users` points |
| `panel_setting_api.py` | the `/api/setting` points + the panel's time zone |
| `panel_backup_api.py` | the `/api/backup` points: a snapshot of the whole database |
| `panel_seed_api.py` | the `/api/seed` points: selected tables over a live database |
| `panel_static.py` | serving `/static` with a mandatory re-check at the server |
| `panel_file.py` | what the last two share: the `data/` directory, name checking, listing |

## 1. ⚠⚠ A permission, not a role name

The point declares **what it takes to be able to do**, not **whom to be**:

```python
@router.delete('/{id}')
async def drop(id: int, user = Depends(panel_auth_need('workflow:delete'))):
```

The `role == 'admin'` comparison cuts off any other full-fledged role: a QA account
got 403 while having all the rights on paper. So **a role's fullness is the match
of its permission set with the catalog**, not the name.

`panel_auth_admin_required` stays for what no permission fits: seed, backups, the web
face to the database. This is not a domain operation, and creating `install:backup`
for it would mean naming a permission the question "are you full-fledged".

## 2. The access contract — `PanelAccess`

Three questions the project must answer:

```python
class OurAccess(PanelAccess):
    def permissions_all(self):        return frozenset(Permission)
    def permissions_of(self, role):   return ROLE_PERMISSIONS.get(role, DEFAULT)
    def roles_all(self):              return None   # roles are created on the fly

panel_access_use(OurAccess())
```

⚠ **The answers must be cheap.** `permissions_of` is called on every request, and a
page queries the points in batches. The role layout is kept in memory and updated on
the project's own occasion. The methods are synchronous for this reason: an
asynchronous signature would invite going to the database right here.

⚠ `roles_all()` gives `None` if roles are created on the fly. A closed list is a
protection against a typo (`admn` would create an account that can do nothing, while
looking like it worked); giving it up, the project takes the checking onto itself.

⚠ An unfamiliar role is **not an error** but an ordinary outcome: a role could have
been created without its permissions being written in. The answer to such must be the
smallest set.

⚠⚠ Did not connect the contract at all — the skeleton works in the "permissions are
not created" mode: the full set for everyone. This is a default, not a hole: a panel
without a catalog behaves like a panel without permissions, that is like before they
appeared. The hole would be the reverse choice — an empty set would lock the
administrator out of its own installation.

## 3. The storage contract — `PanelUserStore`

Where the accounts, roles, and tokens live is a matter of the project's logic. The
interface is one.

The `PanelUserStoreColumn` default covers the simple case: the role as a string in
`user.role`. A project with such a scheme does not need to write anything.

```sql
user              id, username, password_hash, role, created_at
user_access_token id, user_id, token, note, created_at  -- FK, ON DELETE CASCADE
```

⚠⚠ **`token` must hold 43 characters** (`VARCHAR(64)` with room). The token is issued
by `auth_token_new()` — `secrets.token_urlsafe(32)`, that is 43 characters, not 36
like a uuid4. A 43-or-shorter column breaks **silently**: MySQL in non-strict mode
trims, the endpoint returns the full value, the database stores the trimmed one, and
the issued token will not work even once. There will be no row about it anywhere — the
person gets a 401 and goes looking for the error in the headers. Caught on a live
installation where the column was still `char(36)` from the uuid4 times.

⚠ `note` is mandatory too: without it the list of live keys looks like "three tokens
of six characters", and revoking someone else's without revoking your own is
impossible.

A project with roles in a table implements its own:

```python
class RoleTableStore(PanelUserStoreColumn):
    async def get(self, user_id):
        # ... LEFT JOIN role r ON r.id = u.role_id, give r.name as `role`
    async def create(self, username, password_hash, role):
        # ... translate the role name back to role_id

panel_store_use(RoleTableStore())
```

⚠⚠ **Why the contract is on methods, not on swappable queries.** At first the storage
was swapped by SQL strings. That expresses **reading**, but not writing: a project
with `role_id` needs not only to fetch the role name through a `JOIN` but also to
translate the name back to a number when creating. Half the contract would come out
expressible, half not — and a second project would still write its own.

⚠ Every method gives `role` **by name**, not by number: permissions are handled by
the access contract, and it knows the roles by name.

### ⚠⚠ The project's own columns — through `extra`, and only by list

A project's people table may have its own: email, language, links to nodes. The
skeleton does not know about them and should not, but they must not be lost either —
otherwise a page that saved a person would erase half of their card.

So `create`/`update` have an `extra` argument, and the router takes it from the
request body **by a closed list of names**:

```python
panel_user_api_router(extra_fields=('email', 'node_ids'))
```

A list, not a pass-through: let the body pass through whole, and the page would append
any table column — including the one the role is set by, bypassing the role check. What
to do with `extra` is decided by the storage: the default does nothing, because a
simple scheme has no such columns.

⚠ `ON DELETE CASCADE` on the tokens is mandatory: a key issued to a script must not
outlive the person it belonged to.

## 4. ⚠ The field policy

A role may see the entity, but not all of its fields. The mechanism is in the access
contract, the data is the project's:

```python
def fields_allowed(self, entity, action, role):
    if self.is_full(role):   return PANEL_ACCESS_ALL_FIELDS
    return POLICY.get(entity, {}).get(action, {}).get(role, ...)
```

⚠ An extra field on write is **dropped silently**, not answered with a refusal: the
form sends itself whole, and a person shown the field greyed out is not at fault for
it going away. A refusal on each such field would make the page not work.

⚠ `PANEL_ACCESS_ALL_FIELDS` is a separate value, not the full list of names: the field
composition changes with the schema, and "all" must mean "all current".

## 5. Connecting

```python
panel_access_use(OurAccess())          # which permissions and roles
panel_store_use(OurStore())            # where the people live  (may be omitted)

app.include_router(panel_auth_api_router())
app.include_router(panel_user_api_router(view='user:view', manage='user:update'))

await panel_user_seed_admin()
await panel_user_seed_operator()
```

⚠ The router is given **as a function**: were it a module variable, two applications
in one process (that is how the tests live) would get one object with the routes
already attached.

⚠ The permission names at the router are arguments, not hardcoded: the skeleton has no
right to invent names in someone else's catalog. Omitted — the points are open to a
full-fledged one, that is behave as before permissions appeared.

## 6. ⚠ The seed: two conditions, and they differ

| Whom | When it is created | Why so |
|------|-----------------|------------|
| `ADMIN_USERNAME` | the table is **empty** | "the first user": an empty table is itself the mark of a fresh installation, and on a live one a second admin cannot be created by an environment variable |
| `OPERATOR_USERNAME` | no such **login** | the second role usually appears later than the panel, and the "table is empty" condition would never let it be created |

⚠ Neither is "create or update": editing the password in `.env` would silently change
it on a live account, and a forgotten `change-me` in the sample would come back after
every restart.

## 7. ⚠ The domain prohibitions close dead-end states

Each closes a state that has **no way out through the panel**:

- **a role to yourself** — demoting yourself, the administrator loses access to this
  very page, and there is no one to give the role back;
- **delete yourself** — the person is left without an account mid-session;
- **the last full-fledged** — the panel would be left without an owner.

⚠⚠ The last one is counted **by the permission set**, not by the role name, and a
query cannot do it: fullness is a property of the catalog, not of a column. So the
roles are walked in memory; the panel has a few accounts, and the check is called only
on editing a role and on deletion.

The third prohibition is unreachable today: the only path to it is editing yourself,
and that is cut off earlier. It is kept as a safeguard: the "about yourself" rules will
change again.

## 8. ⚠ The small things that would have been expensive

- **The role from the cookie, not from the database.** The dependency hangs on every
  point, and a page queries them in batches every fifteen seconds. The cost: a role
  change arrives after re-login, but no later. A token's role is always fresh — it is
  read on every request.
- **The "somehow" role = empty.** Not `admin` and not `operator`: an empty one has no
  permissions under any catalog, that is the unknown gets the least.
- **The hash is always compared**, even when the login is absent: a fast refusal would
  reveal which logins exist.
- **403, not 404** on a missing permission: the page exists, the person sees it at a
  colleague. "Not allowed" is clearer than "no such".
- **The token is shown once** — in the answer on issuance. In the list only a six-
  character tail: enough to tell your key from someone else's, not enough to use it.
- **`panel_auth_need` requires all the listed permissions**, not any of them: a point
  that would get by with one of two is usually actually two points.


## 9. ⚠⚠ Backup and seed are different things, and confusing them is expensive

| | Backup | Seed |
|---|---|---|
| what | the **whole** database | **selected** tables |
| how it lands | a full **overwrite** | `INSERT IGNORE` over the live one |
| why | disaster | carrying what was created by hand |

So the pages are different too, and the routers, though their file work is one — and
it is factored out into `panel_file.py`.

⚠ The file-name check lives **there, in one copy**, and it is not line-saving: the
name comes from the request and goes into a filesystem path. Two copies of the check
would diverge the day one is fixed, and a missed `../` there — reading someone else's
file.

⚠ The only domain knowledge in the seed is `runtime_tables`: which tables the work of
the installation itself accumulates, not the human. It comes as an argument: the
skeleton has no right to guess what is the project's working one.

⚠ The backup's **last file must not be deleted**. "Cleaned up the old stuff" and "left
without a single copy" look the same exactly until the day the copy is needed. The seed
has no such ban: it is an export, not the only copy of the data.


## 10. ⚠ Sign-in: three points, and there must be no copies of them

`/auth/login`, `/auth/logout`, `/auth/me` — fifty lines that the three panels had
written three times. The third copy had by then lost half the rules: its own query
instead of `panel_auth_user_check`, its own rule about the first user (it already lives
in the storage) and **instant refusal on an unknown login** — that is, logins can be
enumerated by response time.

⚠⚠ The hash is compared **always**, even when the login is not in the database. This
is not over-caution: without it "no such user" answers noticeably faster than "wrong
password", and name enumeration becomes possible without a single password guess.

⚠ The `/auth` name is fixed: it is looked at by the session liveness probe in the suite
harness (`clacoto-tools/docs/tool/tests_panel.md`) and by the panel client for one-off checks.

⚠ A project that writes the sign-in into its own event feed gets the `on_login`
argument — the skeleton does not know about feeds.

### ⚠⚠⚠ The enumeration shield: `panel_auth_throttle.py`

Introduced 24.10.2026 by a measurement, not by an apprehension: twelve wrong passwords
in a row gave twelve `401`, the response time did not grow. The only brake was
`bcrypt` (~250 ms), and it is bypassed by parallelism — seven million attempts a day,
that is a dictionary of ten thousand passwords in two minutes.

Each failure doubles the pause: 1, 2, 4, 8 … 15 minutes the ceiling — about a hundred
attempts a day per login. Measured on a live installation: 2, 2, 5, 8, 16, 33 s.

Three rules, violating which zeroes the shield:

1. **Ask BEFORE `panel_auth_user_check`.** `bcrypt` is the most expensive part of
   sign-in; check the shield after it, and the enumeration would still burn the CPU.
2. **The refusal is immediate (`429` + `Retry-After`), not a sleep.** A sleeping request
   occupies a worker, and the shield itself would become a way to take down the server.
3. **All sign-in doors call one counter.** A project may have its own point next to the
   skeleton's; give it its own counter — and the enumeration would go through it.

⚠⚠ There are two counters: by login (0 free attempts, the 15 min ceiling) and by
address (5 free, the 5 min ceiling). The stricter of the two is kept — otherwise a
changed address would lift the ban, and the enumeration would go from ten machines into
ten independent counters.

⚠ A successful sign-in resets both. The owner of a working account may thereby zero out
their address counter — accepted deliberately: the **someone else's** login counter is
not reset that way, and it is the main shield.

### ⚠⚠⚠ What the consumer must do — otherwise the shield locks everyone out

**Start the server with `--proxy-headers`.** Behind a reverse proxy,
`request.client.host` receives the proxy's address, the same for all requests: the
address counter becomes shared for the whole installation, and the first enumeration
closes the sign-in **for everyone at once**.

```
uvicorn … --proxy-headers --forwarded-allow-ips 127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16
```

⚠⚠ A list of private networks, not your own docker subnet. The stack's network is
declared simply with `driver: bridge`, and the subnet is issued to it by docker —
**different on different installations** (measured: on the developer's machine
`192.0.2.0/24`, on prod `198.51.100.0/24`). A hardcoded string would work on the
developer's machine and silently break prod, and break in the "lock everyone out"
direction.

⚠ `*` must not be set: the slot's port is usually forwarded to the host, and
`X-Forwarded-For` is forged by a string in the request — the shield would be bypassed,
and anyone would be put under the ban. Whom to trust is decided by the **server** by
`--forwarded-allow-ips`; parsing the header by hand in the shield's code would be the
same hole.

⚠ A launch cannot be fixed — the `auth_throttle_ip_enabled = 0` setting: the login
counter works without the address too.

**Roll out the schema with your own migration** — the reference is `schema/auth_attempt.sql`.
The table stores a row per subject, not an attempt journal: an enumeration of a million
attempts leaves two rows.

⚠⚠ The shield makes the suite brittle, and this must be cured in the harness, not in
the cases. The count is kept by login, and any test that misses under the test account
leaves it under `429` for all the following ones. Bought by a fallen run: three files
passed one by one and killed each other together, and the culprit always looked like the
last launched one. The cure — a fixture that removes the count before each case.

### ⚠⚠⚠ `dashboard` — a private repository (since 24.10.2026)

The submodule is closed, and this changes life for everyone who pulls it.

| Road | How to fetch it |
|---|---|
| CI (`actions/checkout` with `submodules`) | a read-only deploy key in the `DASHBOARD_DEPLOY_KEY` secret |
| a server pulling the submodule itself | the same key, arrived through `envs:` at the ssh-action |
| a server receiving the code by `scp` | nothing: the submodules arrive there already assembled |
| a developer's machine | a personal GitHub account |

⚠⚠⚠ The `GITHUB_TOKEN` the checkout pulls submodules with works **only for its own
repository** — it does not help a private submodule at all. Without the key the rollout
falls on `Permission denied` exactly where it used to work silently.

⚠ The address swap to ssh is **pointwise**, only for `dashboard`:

```
git config --global url."git@github.com:acme/dashboard".insteadOf \
                       "https://github.com/acme/dashboard"
```

A general `https://github.com/` swap would send the project's own repository by ssh too,
and the public `clacoto`, which does not need ssh at all.

⚠ The key — `dashboard`'s own deploy key, one for all projects, and **read-only**:
stolen from a runner, it gives neither write nor access to anything else.

⚠⚠ Checking access with a local `git ls-remote` is useless: the credential helper will
substitute the owner's personal token, and a closed repository will answer like an open
one. An honest probe — without the helper:
`git -c credential.helper= ls-remote https://github.com/acme/dashboard.git`.


## 11. ⚠ Static: the serving is shared, the files are the project's

`panel_static_files(path)` instead of your own `StaticFiles` subclass. It was written
in three projects three times, under three names, and set the same header.

⚠⚠ `Cache-Control: no-cache` is mandatory. Starlette gives `ETag` and `Last-Modified`,
but **not** `Cache-Control`, and without it the browser caches heuristically — by the
file's age. A page loads new HTML with an old ES module and falls with "does not export
timeFull", although the export is there on the server. Browsers additionally keep the
modules in the tab's memory: an ordinary refresh does not help.

`no-cache` is "re-check before use", not "do not cache": a 304 without a body comes
almost always.

⚠⚠ **The CSS and JS files themselves do not move into `.clacoto/core`** — it is a
submodule for Python scripts, it has not one file of markup. The shared static lives in
its own repository (`dashboard`), which the project connects alongside:

```
<project>/
  .clacoto/core/   ← the Python layer's scripts
  dashboard/       ← static, templates, the frame
```

Here — only the harness: `panel_static_files(own, shared='dashboard')` searches the file
**first at the project, then in the shared one**.

⚠⚠ The directory order is a contract: yours first. This is the only way to deviate from
the shared look without breaking the others. A live example — `common.css`: it matches
the two panels and lies in the shared one, and a third has its own, and it sees its own.

⚠ Searching over two directories, not a second `/static/shared` path: a second path
would mean editing every page that connects these files — `notification.js` is called by
35 pages in one project alone.

⚠ What moves into `dashboard`: a file that **already matches** by checksum at two
projects and must further change at both at once. Right now that is 347 lines out of
~106 000 of the whole frontend — the rules and the measurement are in its `README.md`.

### ⚠⚠ The version stamp is computed by the same directories

`panel_static_url('js/x.js', own, shared)` gives `/static/js/x.js?v=1756800000` — the
file's edit time. Without the stamp `no-cache` does not save: an ES module, **already
loaded into the tab**, is not re-requested at all, the page takes it from memory, and an
ordinary refresh does not help. That is how it was — new HTML with an old module and
"does not export timeFull" with the export alive.

The directory order here must match the order at serving. If they diverge — the stamp
would be computed by one file while another is served; a shared file would have no stamp
at all, and the module from `dashboard` would stick in the tab's cache forever. Caught
by the suite right after the static moved into the submodule, not on prod.
