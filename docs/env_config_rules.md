# Env & Config Rules — environment, secrets, settings

> Two different places for configuration: the **environment** (infrastructure, secrets, set at
> deploy) and the **settings table** (what is changed in the UI without a restart). Secrets never
> leave the environment.

## 1. The environment file triad

| File | In git | Purpose |
|------|-------|-----------|
| `.env` | ❌ | working values of the current installation |
| `.env.dist` | ✅ | template: all keys with empty/safe values |
| `.env.local` | ❌ | local overrides and credentials for tests |

**A new variable is added to both files at once** — into `.env` (so it works) and into
`.env.dist` (so it works for everyone else). Forgot `.dist` — the next person spends half a day looking for
a `KeyError`.

`.env.local` is not a copy of `.env` but the list of differences of a specific machine: the loader reads it
**on top of** `.env` and only overrides keys. A key is absent from it — the value from
`.env` applies, the file itself is absent — plain `.env` applies. Therefore `.env.local` holds exactly what
differs from the installation on this machine, and nothing else.

`.env.local` loads with override of existing environment variables — otherwise it is
pointless: the orchestrator gives the container `.env` as real variables already, and
plain `load_dotenv` does not touch them, and the file silently affects nothing.

Service hosts are set in the environment as **orchestrator service names**, not `localhost`.
Consequence: the application starts only inside its composition; an attempt to raise a
process "just like that" on the host will not resolve names and will fall.

## 2. Secrets

1. **Documentation, commits and shell history contain no secrets.** Not once, not "for example".
   The value is read from the environment file at call time.
2. **Passwords are not passed as command-line arguments** — arguments are visible in the process
   list. Only through a process environment variable.
3. **The prod environment is delivered as one CI secret** and rewrites the file entirely.
   Hence the main rake: **a variable added by hand on the server disappears at the
   next deploy**. A new prod variable is added to the CI secret, not on the server.
4. Rotating a secret — editing the CI secret and a deploy, not `ssh` and `nano`.

## 3. The settings table: what changes without a restart

The environment is about infrastructure. Everything a person should change in the UI lives in the database.

### Scope

A setting is addressed by a pair: **key + scope**. Typical scopes — global, per node
(installation/service), per user. Value resolution — from narrow to wide:
user → node → global.

### Manual upsert is mandatory

> ⚠️ **`UNIQUE INDEX` does not catch duplicates when part of the key is `NULL`.** SQL counts `NULL`
> as unequal to `NULL`, so `(key, node_id=NULL, user_id=NULL)` will insert as many times
> as you like, and `INSERT ... ON DUPLICATE KEY UPDATE` will not fire.

So writing a value is done manually:

```python
# UPDATE by key and scope; if nothing updated — INSERT
rowcount = await update(...)
if rowcount == 0:
    await insert(...)
```

The alternative — forbid `NULL` and store `0` as "no scope". The choice is one of the two, but
a deliberate one: silent setting duplicates are a very expensive bug to debug.

### Service values

Settings the code writes (counters, last run, caches, chosen data sets) are
marked with the "dynamic" flag and **hidden from the UI**. Otherwise the settings list
turns into a dump where the person has nothing to edit.

## 4. Config for the frontend

The frontend needs some environment values (external URLs, feature flags, limits). For this
one endpoint is made, returning an **explicitly enumerated allowlist** of keys.

> ⚠️ **Secrets never get in there.** Everything this endpoint returns is visible in DevTools
> to any user. The allowlist is an enumeration, not a mask filter.

On the client — one loader with deduplication: parallel calls must return the same
promise, otherwise ten components will make ten requests at page start.

## 5. New-setting checklist

1. Decide where it belongs: the **environment** (infrastructure/secret, needs a restart) or
   the **settings table** (a person edits it, applies immediately).
2. Environment → add to `.env` **and** `.env.dist`; for prod — to the CI secret.
3. Table → define the scope and the default for the case of no record.
4. Needed on the frontend → add the key to the config-endpoint allowlist, **checking it is
   not a secret**.
5. Read the read path: is there meaningful behavior when the value is entirely absent.

## Rakes

1. **`.env.dist` forgotten** — everyone falls except the author
2. **A prod variable added on the server** — erased by the next deploy
3. **`UNIQUE` with `NULL`** — silent setting duplicates, "the setting does not apply"
4. **A secret in the config-endpoint** — a leak into the browser
5. **No default** — the application falls on a fresh database where the setting record does not exist yet
6. **`localhost` instead of a service name** — works locally, does not work in the composition