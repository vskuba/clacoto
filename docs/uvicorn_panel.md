# A client of a running panel: logged in, checked, re-logged in by itself

> Checking a raised panel by hand costs three repeating steps: to log in
> (with a JSON body — a form gives a 422), not to mix up the cookie's domain, to re-login after
> a restart. `uvicorn_panel_client()` does this for the caller: the address from
> a `BASE_URL` or a `compose ps`, a login under an account from a `.env`, an auto-relogin on 401.
> The tool is `clacoto_tools/uvicorn_/uvicorn_panel.py`,
> the CLI: `python3 -m clacoto_tools.uvicorn_.uvicorn_panel GET /api/...`.

## 1. The panel's address is taken from a fact, not from a head

`uvicorn_panel_base()` first calls a `BASE_URL` (the project itself knows how its
panel is seen from outside), otherwise it looks at a `docker compose ps` in the **main deployment**
(compose remembers the project from the directory it was raised from — in a worktree without
this, "service is not running") and takes the published port of the service with a `uvicorn`
in the name. The address is always `127.0.0.1:<port>`: a cookie is set on the same host with which
the panel is asked, otherwise the cookie's domain and the query's address drift apart and the query arrives
without it — a silent 401 instead of an answer.

`root` (the same as `--root`) aims both the address and the account at a **neighboring** checkout:
the port is searched in its `compose ps`, the `ADMIN_*` are taken from its `.env`. One's own
`BASE_URL` is deliberately not looked at — it holds the address of one's own panel, and mixing it into someone else's
would mean hitting the wrong place.

```bash
python3 -m clacoto_tools.uvicorn_.uvicorn_panel GET /api/browser/scenario --root ../<neighboring project>
```

## 2. The client: logged in once, you do not remember about the cookie

`await uvicorn_panel_client()` — a query-ready `httpx.AsyncClient`: the cookies
are correct, the account from the `.env` (`ADMIN_USERNAME`/`ADMIN_PASSWORD`), a 401 is fixed
by itself — one re-login and a repeat of the query inside `request()`. The hand writing
a check must not remember about logging in: a login is part of the client, not of the test.

⚠ The client sits on a common transport (`http_pool`) and **it is not closed**:
an `async with` would close the transport — and with it the foreign calls.

## 3. A state's point: `web_state` — a handler + fields → a value

When the question sounds "what does the handler answer" and demands neither a browser nor
asynchrony, there is no reason to lay out a client: `web_state(url, params=…, method=…)`
(the file `clacoto_tools/web_/web_state.py`) — the same logged-in client, but as a point: logged in under
an account from a `.env`, took off the `{'result': …}` envelope, gave the content; errors —
in words, as the panel answered. The difference from § 2: `uvicorn_panel_client()` is a
ready client for a **series** of queries with a re-login, `web_state` is one
question in one call, without an `await` outside.

```bash
python3 -m clacoto_tools.web_.web_state '<handler url>' --params '<field>=<value>'
```

## Pitfalls

- **`/auth/login` does not take a form** — a JSON object, on a form a 422; it is better
  to check on a live body, not on your own stub.
- **a cookie dies with the process**: after a restart an old client waits for a 401 on each
  query; the auto-relogin in the client is exactly about this, by hand this is forgotten.
- **`localhost` ≠ `127.0.0.1`** for a cookie jar: a cookie's domain is reconciled with the query's
  address — in this module that is the same `base_url`, by hand this drifts apart.
