# A client of a running panel: logged in, checked, re-logged in by itself — find the panel address, log in from .env, and recover from 401

> Find the panel's address from a fact, log in under an account from `.env`, and re-login automatically on 401.

Search: logged in client for running panel, panel address from compose ps, auto relogin on 401, request panel under admin account, base path and validation helpers

## 1. What it is for

Checking a raised panel by hand costs repeating steps: log in with a JSON body (a form gives 422),
do not mix up the cookie's domain, and log in again after a restart. `uvicorn_panel_client()`
does this for the caller: the address from `BASE_URL` or `compose ps`, a login under an account
from `.env`, and an automatic re-login on 401. `uvicorn_base` owns the path prefix a panel is
served under. `uvicorn_validation` turns pydantic field errors into one human phrase.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_panel GET /api/browser/scenario
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_panel POST /api/action --body '{"key": "value"}'
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_panel GET /api/browser/scenario --root ../neighbor
```

`--base` sets the panel address; `--root` points at a neighbouring checkout and takes its address
from compose and its `ADMIN_*` from its `.env`. `--body` is the JSON body.

## 3. The panel's address is taken from a fact, not from a head

`uvicorn_panel_base()` first calls `BASE_URL`, because the project knows how its panel is seen
from outside. Otherwise it looks at `docker compose ps` in the main deployment and takes the
first published port of a running service with `uvicorn` in the name (a `0` port is skipped;
`--service`/`service` picks another substring). Compose remembers the project from the
directory it was raised from; in a worktree without the main deployment the run stops with
`the panel is not visible in compose ps … — is the container raised?`. The address is always
`127.0.0.1:<port>`: a cookie is set on the same host the panel is
asked on, otherwise the cookie's domain and the query's address drift and the query arrives
without it, a silent 401.

`--root` aims both the address and the account at a neighbouring checkout: the port is searched in
its `compose ps`, and `ADMIN_*` are taken from its `.env`. Your own `BASE_URL` is not looked at,
because it holds the address of your own panel.

## 4. The client: logged in once, you do not remember about the cookie

`await uvicorn_panel_client()` returns a query-ready `httpx.AsyncClient`: cookies correct, the
account from `.env` (`ADMIN_USERNAME`/`ADMIN_PASSWORD` — without them the login quietly goes as
`admin`/`change-me`, and the failure message names the account actually used), and a 401 fixed by
one re-login and a repeat inside `request()` — exactly one repeat, then the answer as it is. The code writing a check must not remember about logging in.

The client sits on a common transport (`http_pool`) and is not closed: an `async with` would close
the transport and with it the foreign calls. The CLI prints `status N bytes` and the first 4000
characters of the answer; the exit code is 0 on any HTTP status — only a login failure or a
missing panel stops it.

## 5. A state's point: web_state — a handler plus fields to a value

When the question is "what does the handler answer" and needs neither a browser nor asynchrony,
there is no reason to lay out a client: `web_state(url, params=..., method=...)` in
`clacoto_tools.web_.web_state` is a one-question point: it logs in under an account from `.env`
with its own client, removes the `{'result': ...}` envelope, and returns the content; errors in
words as the panel answered. `uvicorn_panel_client()` is a ready client for a series of queries
with re-login; `web_state` is one question in one call, without an outer `await`.

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.web_.web_state '<handler url>' --params '<field>=<value>'
```

## 6. Worked example

Read a panel endpoint, then post a change:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_panel GET /api/browser/scenario
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_panel POST /api/browser/scenario --body '{"enabled": true}'
```

Both calls use the same address and account rules. If the cookie expired, the client re-logs in
and repeats once. A 422 from a form body means the endpoint expects JSON.

## 7. Pitfalls

- `/auth/login` does not take a form; a form gives 422. Send a JSON object, and check it on a
  live body, not on your own stub.
- A cookie dies with the process. After a restart an old client waits for a 401 on each query;
  the automatic re-login is exactly for this.
- `localhost` and `127.0.0.1` are different cookie domains. The module uses one `base_url` for
  both; by hand they drift apart.
- `BASE_PATH` is not visible to the application: the proxy cuts it off. Templates write paths
  with `{{ base }}`; code uses root paths. The trailing slash is removed, because `//static`
  would be read as another host. The value is read once, at module import, from `BASE_PATH` in
  the environment, so a `.env` edited after the import does not move the prefix.
- A validation error is a list of objects. `uvicorn_validation` turns it into one phrase for the
  form; the response shape is `{"detail": "..."}` like other refusals. Only the first three
  errors are phrased (duplicates collapse), and the phrase is built from the error's type and
  field, not from pydantic's wording.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c7fca0d9
uvicorn_base  ff94eb13
uvicorn_panel 7d677f7a
uvicorn_validation b60b9be9
-->
