# mcp_kit — the server side of the shared MCP tools

> `mcp_server`, `mcp_tool`, `mcp_auth`, `mcp_error`, `mcp_task`, `mcp_limit`, `mcp_audit`
> and `mcp_testing` build one MCP server from plain Python functions, publish it on HTTP or
> stdio, guard it for production, and test it without a port; `mcp_demo` is the runnable
> template.

Search: mcp server toolkit, create mcp server, register mcp tool with annotations, mcp api key auth, test mcp server in memory, mcp long running job tool, rate limit mcp server, audit mcp calls

## 1. Purpose

The client side (`mcp_client`, `mcp_config`) calls a server that lives somewhere else. The
kit on this page is the other end: it turns a plain function into a tool a client directory
accepts, guards it so a crash reaches the agent as one actionable line, takes an API key on
both transports, runs long jobs behind a `job_id` pair, limits and meters callers, audits
every call, and answers over HTTP mounted into an existing FastAPI app or over stdio for a
subprocess launcher. Idempotency lives beside the other function utilities
([function_idem](function_idem.md)), signed download links under auth ([auth_signed](auth_signed.md)).

## 2. Run it

The demo server is the template for any client work — two synthetic notes tools, one
read-only and one destructive, over either transport:

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.mcp_.mcp_demo --http 8791   # Streamable HTTP at /mcp
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.mcp_.mcp_demo               # stdio (default), for a launcher
DEMO_MCP_KEY=secret PYTHONPATH=clacoto-tools python3 -m clacoto_tools.mcp_.mcp_demo --http 8791  # with an API key
```

Your own server is the same kit in five lines:

```python
from clacoto_tools.mcp_.mcp_auth import mcp_auth_verifier_new
from clacoto_tools.mcp_.mcp_server import mcp_server_mount, mcp_server_new
from clacoto_tools.mcp_.mcp_tool import mcp_tool_add

def note_get(note_id: str) -> dict:
    """Read one note by its id."""
    return {'id': note_id, 'body': 'text'}

server = mcp_server_new('notes', '0.1', hosts=['mcp.example.test'],
                        verifier=mcp_auth_verifier_new(lambda key: {'id': 'owner'} if key == 'k' else None))
mcp_tool_add(server, note_get, title='Get a note', read_only=True)
mcp_server_mount(fastapi_app, server)  # or mcp_server_stdio(server) for a subprocess
```

## 3. The server: `mcp_server`

`mcp_server_new(name, version, instructions=None, hosts=None, verifier=None, guards=None)`
wraps the SDK's `MCPServer` with the settings learned the hard way: a `token_verifier` only
takes effect paired with `AuthSettings`; the SDK's localhost-only host allow-list answers
`421` to every real hostname unless `hosts` names the deployment — and a verifier without
hosts is refused at construction, since both failure shapes are configuration bugs. An
anonymous local server may omit `hosts`. `mcp_server_mount(app, server, path='/mcp')`
serves the Streamable HTTP endpoint inside the host app and runs the session manager inside
the host lifespan (a mounted sub-app's own lifespan never runs); mount last, the catch-all
mount swallows any route added after it. `mcp_server_stdio(server)` serves the same server
on stdin/stdout, moving log streams to stderr so the protocol channel stays clean.

## 4. Tools: `mcp_tool`

`mcp_tool_add(server, func, *, title, read_only, destructive=False, idempotent=False,
open_world=False, name=None)` registers a function as a tool: the description is the
docstring's first paragraph, a missing type hint or docstring is refused, and `title` plus
the `readOnlyHint`/`destructiveHint` annotations are always set. `mcp_tool_lint(server)`
reports what a raw SDK registration left out. A typed return (`dict[str, Any]`, a model —
not a bare `dict`) produces `structuredContent`.

## 5. Access: `mcp_auth`

`mcp_auth_verifier_new(lookup, env_name=None)` builds an API-key verifier for the SDK's
auth middleware: `lookup(key) -> dict | None` may be sync (run in a thread, never on the
event loop) or async; the caller dict travels as `AccessToken.claims`.
`mcp_auth_key_new()` mints a (`mk_live_…` plaintext, SHA-256 hash) pair, and
`mcp_auth_lookup_hashed(fetch_by_hash)` wraps a store keyed by the hash — a record carrying
its own `'key_hash'` is matched with `hmac.compare_digest` before it is trusted.
`X-API-KEY` is normalized to `Authorization: Bearer` by `mcp_auth_http_wrap`, and
`mcp_auth_stdio_login` binds the caller from the environment before the stdio loop starts.
`mcp_auth_caller()` answers who is calling, from the HTTP token context or the stdio
binding — an OAuth JWT verifier can be added later behind the same `TokenVerifier`
interface without touching callers.

## 6. Errors: `mcp_error`

`mcp_error_wrap(func)` guards every registered tool: a `McpToolError` passes its message
through unchanged, any other exception becomes one scrubbed sentence for the agent
(`ClassName: first line`, secrets cut, no stack trace) and the full error goes to the log.
`mcp_error_expect` re-catches guard refusals raised above the wrap, so a rate-limit answer
still arrives as `is_error` content.

## 7. Long jobs: `mcp_task`

The SDK ships the *types* of the Tasks extension but not its runtime (`mcp_types/methods.py`:
`tasks/*` are "deliberately absent"), so the kit speaks the shape every client understands:
`mcp_task_add(server, func, title=..., backend=...)` registers the function whose first
argument is `progress` as a tool that answers `{job_id, status}` at once, plus the companion
`<name>_status(job_id)` returning `{status, progress: {percent, message}, result, error}`.
Job backends: `mcp_task_backend_memory()` (thread in this process) and
`mcp_task_backend_rq()` (the layer's RQ worker; the job function must be module-level
importable). `mcp_task_cancel(backend, job_id)` is cooperative: the function learns at its
next `progress()` call. Answers expire with the TTL — a late poll gets `gone`, not a guess.

## 8. Guards: `mcp_limit`, `mcp_audit` — one switch for all tools

`mcp_server_new(guards=[...])` lists callables `guard(name, fn) -> fn` that `mcp_tool_add`
wraps around **every** registered tool, in the order a call flows through them. Products
switch on production behavior in one place:

```python
server = mcp_server_new('notes', '0.1', hosts=['mcp.example.test'], verifier=v, guards=[
    mcp_audit_guard(sink=...),                 # first: records everything, also refusals
    mcp_limit_guard(mcp_limit_new(rate=5, burst=10)),  # token bucket per caller
    mcp_meter_guard(meter, units_of=lambda r, kw: r['pages'], kind='pages', cap=1000),
    function_idem_guard(),                     # keyed by the `idempotency_key` argument
])
```

`mcp_limit_new(rate, burst)` is a token bucket per caller; `mcp_limit_guard` refuses over
rate with "retry in N seconds" as an actionable `McpToolError`. The sister module `mcp_meter`
counts billable units per caller per period (`mcp_meter_new`, `mcp_meter_guard`, and
`records()` as the seam billing reads). Both take memory or Redis stores. `mcp_audit_guard(sink=None)` writes one record per call — caller,
tool, start, duration, **sizes** in bytes, status `ok`/`error`/`limited`, error class — and
never the payloads; a broken sink logs once and never breaks the call.

⚠ Order: audit first so it also sees limit refusals (their `limited` status comes from the
`McpLimitedError` marker), then limit (before idempotency spends a key), then idempotency —
error wrapping is applied by `mcp_tool_add` itself, innermost around the function.

## 9. Testing: `mcp_testing`, `mcp_demo`

`mcp_testing_client(server)` opens the SDK's memory transport with a live `ClientSession`;
`mcp_testing_tools(server)` and `mcp_testing_call(server, tool, arguments)` are the usual
one-liners on top of it. `mcp_demo_server_new(hosts=None, key=None)` builds the two-tool
demo server in-process for tests; the module itself is the runnable CLI (§ 2).

OAuth 2.1 — dynamic registration, CIMD, consent and rotating refresh tokens — lives on its own page: [oauth](oauth.md).

`mcp_openapi` turns somebody else's OpenAPI description into tools on the same server — load, pick, register: [mcp_openapi](mcp_openapi.md).

Handing a finished server over — a registry `server.json`, a `.mcpb` bundle, connection snippets and the connector-directory check: [mcp_publish](mcp_publish.md).

## 10. Known problems

- **A mounted lifespan is the host's.** Mounting after the app started, or mounting
  without entering the host lifespan, leaves the session manager's task group unstarted
  and every request fails.
- **Bare `dict` returns are not structured.** Only a typed `dict[str, Any]` (or a model)
  produces `structuredContent`; a plain `-> dict` answers in text only.
- **A `Host:` without a port needs the bare entry.** The SDK's `host:*` pattern matches
  only with an explicit port, so `mcp_server_new` lists both shapes.
- **Stdio is stdout-only.** Anything printed to stdout except protocol frames corrupts
  the channel; tools must log, not print.
- **The RQ job function must be importable.** Lambdas and nested functions cannot ride a
  queue; the backend refuses them at submit.
- **Limits are eventual on Redis.** The bucket is read and written per call, so two workers
  can each let one call through at the very edge; the meter increments atomically.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4ea5c703
mcp_audit     f8d89c2a  unverified
mcp_auth      7303126d  unverified
mcp_demo      845446ff  unverified
mcp_error     5154a0f2  unverified
mcp_limit     a58675c9  unverified
mcp_meter     1f46a309  unverified
mcp_server    68458956  unverified
mcp_task      1953bef1  unverified
mcp_testing   44068060  unverified
mcp_tool      5f0573be  unverified
-->
