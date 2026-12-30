# oauth_ — OAuth 2.1 authorization server for MCP

> Let claude.ai and Claude Code "Connect" to an MCP server: dynamic registration and CIMD
> clients, PKCE codes, a consent screen, and rotating refresh tokens — with the product
> supplying only a login, five tables, and an hourly sweep.

Search: oauth 2.1 authorization server, claude.ai connect, dcr pkce, cimd client id metadata document, refresh token rotation, sweep expired oauth rows

## 1. Purpose

The server side of an MCP connection, for clients that do not take an API key: `oauth_provider_new`
is the SDK's `OAuthAuthorizationServerProvider` over an `oauth_store`, and `oauth_routes_new`
builds the Starlette routes around it. The SDK owns `/token`, `/register` and `/revoke`; this
layer owns where clients, codes and tokens live, who is logged in, and how a consent screen
becomes a code. The product owns exactly four things, listed in § 3.

## 2. Run it

Wire the provider into an MCP server mounted in the host app, then add the authorization
routes next to it:

```python
from clacoto_tools.mcp_.mcp_server import mcp_server_mount, mcp_server_new
from clacoto_tools.oauth_.oauth_provider import oauth_provider_new
from clacoto_tools.oauth_.oauth_routes import oauth_routes_new
from clacoto_tools.oauth_.oauth_store import oauth_store_new_mysql

provider = oauth_provider_new(
    'https://mcp.example.test', oauth_store_new_mysql(),
    login_user=login_user, login_url='https://panel.example.test/login',
    allowed_scopes=['read', 'write'],
    resource_urls=['https://mcp.example.test/mcp'])
server = mcp_server_new('notes', '0.1', hosts=['mcp.example.test'],
                        oauth_provider=provider,
                        resource_url='https://mcp.example.test/mcp', scopes=['read'])
app.routes.extend(oauth_routes_new(provider, valid_scopes=['read', 'write']))
mcp_server_mount(app, server)
```

`oauth_app_new(provider, valid_scopes=…)` is the standalone Starlette app for tests and small
servers. A resource-server-only deployment uses `mcp_auth_oauth_verifier_new(provider,
resource_url)` instead, so `mcp_auth_caller()` does not change.

## 3. What the product must provide

1. **Public HTTPS on port 443.** CIMD client ids are `https://` URLs on port 443, and the
   issuer is compared as a string by clients — a canonical issuer computed once from
   `issuer_url` (`str(AnyHttpUrl(issuer_url))`) feeds both the metadata `issuer` and the `iss`
   parameter on success and error redirects. A trailing slash on a root issuer is part of that
   canonical form; do not "fix" it away.
2. **`login_user(request)` returning a stable id.** The consent CSRF token is an HMAC over the
   pending record's secret and the user's stable subject (`id` or `subject` — names and emails
   can change or repeat). With no user, consent redirects to `login_url?next=<consent URL>`;
   with a user it shows the form.
3. **The five tables plus a sweep cron.** Apply `oauth_ddl(prefix)` / `OAUTH_DDL` in the
   project's own migration (the layer runs no migrations). Expired rows never die on their
   own — call `await store.sweep_expired()` hourly:
   ```python
   # cron / scheduler job
   counts = await provider.store.sweep_expired()
   ```
   It drops codes, pending authorizations and tokens past `expires_at`, and a family marker
   only once no token of that family still lives (`expires_at` NULL or in the future) and the
   marker is over an hour old — the marker must outlive every token it revokes. Clients (DCR
   registrations) never expire. It returns `{'codes': n, 'pending': n, 'tokens': n, 'families': n}`.
4. **The resource URL and a truthful `client_ip`.** `resource_urls` binds `/authorize` to this
   deployment's resource (RFC 8707); pass exactly one and omitted requests bind to it. Rate
   buckets key on `client_ip(request)` — the default is the direct peer, so behind a reverse
   proxy pass one reading `X-Forwarded-For`, but only when the proxy is trusted.

## 4. How it works

`oauth_provider` owns the flow: `authorize()` stores a pending authorization (state, scopes,
PKCE challenge, redirect URI, resource, CSRF token) and answers with the consent URL;
approval mints a single-use code (60 s, bound to client, redirect URI, challenge and
resource) and redirects with `code` + `state` + `iss` (RFC 9207). Codes are single-use:
`consume_code` is an atomic `UPDATE … WHERE used = 0`, and the loser re-reads with
`SELECT … FOR UPDATE` so a REPEATABLE READ snapshot cannot make it look unused. Refresh
tokens rotate on a CAS over `state='active'`; presenting a rotated one again revokes the
whole family (reuse detection), and a family marker is set before its tokens flip, so a
mint still in flight sees it and gives up.

`oauth_store` is one small async interface, two implementations: in-memory for tests and
single-process servers, MySQL through the layer's `mysql_get_db_async` pool for real
deployments. Records are plain dicts, epoch seconds for times, lists and dicts as JSON
text in MySQL; `oauth_ddl(prefix)` / `OAUTH_DDL` returns the five `CREATE TABLE`
statements (`oauth_clients`, `oauth_codes`, `oauth_tokens`, `oauth_pending`,
`oauth_families`), `sweep_expired` is the hourly cleanup, and tokens are stored by hash
only. `public_clients_only=True` is the default: DCR then issues only public clients
(`token_endpoint_auth_method='none'`, no secret stored at all), which suits Claude-style
PKCE clients — the SDK's `ClientAuthenticator` compares a client secret in plain text, so
a stored secret would be a liability, not a feature.

`oauth_routes` builds the Starlette routes: RFC 8414 metadata (also at
`/.well-known/openid-configuration`), `/authorize` → login hand-off → consent → code,
`/token` (code + rotating refresh tokens), `/register` (RFC 7591 DCR), `/revoke`, and the
consent endpoint. `/token` and `/register` are rate-limited per IP through an `mcp_limit`
bucket. `oauth_consent` renders the consent form — GET only for a logged-in user, POST
checks the CSRF token, pops the pending authorization, and redirects with a code (approve)
or `access_denied` (deny); everything client-controlled is HTML-escaped, and the page can
be restyled by swapping `oauth_consent_render` or serving its own page that POSTs to the
same endpoint. The SDK (mcp 2.4.1, `mcp/server/auth/`) owns the token / register / revoke
handlers and `BearerAuthBackend` / `RequireAuthMiddleware` (401 vs 403,
`WWW-Authenticate: Bearer resource_metadata=…`); tokens are opaque, stored hashed, and
bound to `resource` and scopes.

`oauth_cimd` handles a `client_id` that is an HTTPS URL: the document at that URL *is* the
client metadata. The fetch is the security-critical part — port 443 only, every resolved
address must be public (the connection goes to the checked IP, no second DNS lookup),
body capped at 64 KiB, the whole fetch bounded by one deadline (a deadline-aware socket
covers the header phase too, `read1` the body), at most three redirect hops, each
re-checked. Fetches run on their own `CapacityLimiter(4)`, not the app's shared thread
pool, results are cached for five minutes, and `/authorize` rate-limits only an uncached
CIMD URL. `oauth_redirect` is the one redirect-URI scheme rule shared by DCR registration
and CIMD documents: `https://…`, `http://…` only for loopback hosts, or a private-use
scheme for native apps — markup schemes (`javascript:`, `data:`, `file:`, `vbscript:`,
`blob:`), fragments and userinfo are refused, and loopback URIs may use any port.

One audience trap sits beside this page, in `mcp_server_new`: with an API-key verifier
(`mcp_auth_verifier_new`) a `resource_url` does **not** turn on the audience check —
`validate_token_resource` stays off for `McpApiKeyVerifier`, because an API key carries no
RFC 8707 resource. The audience check turns on with `oauth_provider` (always) or with a
non-API-key verifier such as `mcp_auth_oauth_verifier_new`.

## 5. Panel session adapter

The panel repository is untouched; the adapter lives in the MCP product:

```python
async def login_user(request):
    session = panel_session_of(request)  # project-specific: cookie -> session record
    return {'id': session['user_id'], 'email': session['email']} if session else None
```

`login_url` points at the panel login with `?next=<consent URL>`; the user signs in there
and lands back on the consent screen, still bound to the same pending authorization.

## 6. Connect from claude.ai / Claude Code

Local demo (loopback only, in-memory store, test login):

```bash
python -m clacoto_tools.mcp_.mcp_demo --http 8799 --oauth
claude mcp add --transport http mcp-demo http://127.0.0.1:8799/mcp
```

For claude.ai, add the server as a connector (`claude mcp add --web <name> <url>`), approve
the consent screen in the browser, and the token is stored by the client. A production URL
must be public HTTPS — a `127.0.0.1` address only works for a local Claude Code, never for
claude.ai.

## 7. Tested — and not tested

Tested: the full DCR flow and the CIMD flow end-to-end over real HTTP against the SDK's own
`OAuthClientProvider` (401 → metadata → authorize → consent → code → PKCE token →
`tools/list` / `tools/call` with `mcp_auth_caller()`, refresh, reuse refused, revoke → 401,
missing scope → 403); MySQL races at 50× (code exchange in autocommit and open-transaction
modes, refresh rotation, `pop_pending`, family vs mint); `@modelcontextprotocol/conformance`
authorization scenarios (metadata 2/2, code grant 1/1) and server scenarios.

**Not tested against the real claude.ai**: the connector flow, its stored client metadata
document, and the exact consent UX there. The CIMD end-to-end test injects the document
fetch (public-IP resolver), so the real TLS fetch path is covered by unit fakes, not a live
host. Redis-backed limit/meter stores and a production `mysql_get_db_async` pool (host/port
apply only on first pool creation) are likewise not exercised against a real deployment yet.
The MySQL live test (`oauth_store_live_test.py`) needs a disposable container — its docstring
carries the command:

```bash
docker run -d --name oauthkit-mysql -p 3339:3306 -e MYSQL_ROOT_PASSWORD=rootpw \
    -e MYSQL_DATABASE=oauthkit --default-authentication-plugin=mysql_native_password mysql:8.0
```

## 8. Known problems

- **Public HTTPS on port 443 is not optional.** CIMD ids, the issuer string comparison and
  the metadata document all assume it; a local address works for Claude Code only.
- **A `client_ip` that lies breaks the buckets.** Behind a proxy, the direct peer is the
  proxy itself — every client shares one rate bucket until `X-Forwarded-For` is read from a
  trusted proxy.
- **Expired rows pile up without the sweep.** Nothing deletes codes, pending authorizations
  or tokens on its own; `sweep_expired` must run hourly, and its family-marker grace is an
  hour by design.
- **No client secret by default.** `public_clients_only` (default) stores none; clients that
  need a secret must turn it off and accept the SDK's plain-text comparison.
- **The consent page trusts a stable id.** The CSRF HMAC is bound to `id` / `subject`, so a
  login that returns a fresh or reused value per request weakens the check.
- **The untested edges are the real clients.** Real claude.ai, the real TLS CIMD fetch and a
  production MySQL pool are covered by fakes and a disposable container, not by a deployment.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          162f91ef
oauth_cimd    8c3f898e  unverified
oauth_consent f3adbdcd  unverified
oauth_provider f7594df1  unverified
oauth_redirect d05de7c1  unverified
oauth_routes  c28dac1a  unverified
oauth_store   abade3f5  unverified
-->
