# mcp_openapi — MCP tools from somebody else's OpenAPI description

> Chosen operations of somebody else's OpenAPI document become tools of a kit server: the
> host is fixed, writes are opt-in, and the upstream credential never reaches the agent.

Search: mcp_openapi, openapi to mcp, tools from an api description, serve an existing rest api over mcp

## 1. Purpose

A freelancer gets a client's OpenAPI document and in a few lines has a good MCP server
over that API — with the kit's auth, guards and errors, not a hand-written client.
The document is somebody else's, so it is untrusted: the host is fixed by `base_url`,
never by the document's `servers` or by the agent.

## 2. Run it

```python
from clacoto_tools.mcp_.mcp_openapi import mcp_openapi_load, mcp_openapi_operations
from clacoto_tools.mcp_.mcp_openapi_add import mcp_openapi_add
from clacoto_tools.mcp_.mcp_server import mcp_server_new, mcp_server_stdio

spec = mcp_openapi_load('https://client.example.test/openapi.json')  # URL, path or dict
for entry in mcp_openapi_operations(spec):                            # choose for a human
    print(entry['method'], entry['path'], entry['operation_id'], entry['supported'], entry.get('reason'))

server = mcp_server_new('client-api', '0.1')
result = mcp_openapi_add(server, spec, base_url='https://client.example.test',
                         include=['list_widgets', 'get_widget'],      # explicit: no "everything"
                         upstream_auth={'header': 'X-API-Key', 'value': 'from-the-env'})
mcp_server_stdio(server)                                              # or mcp_server_mount + uvicorn
```

The CLI does the same from the shell:

```bash
python -m clacoto_tools.mcp_.mcp_openapi_add list <url-or-path> [--json]
python -m clacoto_tools.mcp_.mcp_openapi_add serve <url-or-path> --include get_widget,list_widgets [--http 8788] [--upstream-auth-env CLIENT_KEY --upstream-auth-header X-API-Key]
```

## 3. What the modules do

`mcp_openapi` — loading and planning, no server involved:

- `mcp_openapi_load(source)` — a URL, a file path or a dict; JSON or YAML; OpenAPI
  3.0 and 3.1 (Swagger 2.0 gets a clear refusal). `$ref`s stay **lazy**: load checks
  every one is local and resolves, but expands none — so a document with an exponential
  `$ref` tree (Stripe's 8 MB spec, GitHub's 1300 operations) loads in about a second.
  Expansion happens only for the operation being planned, memoised by pointer, cut at
  a depth (30) and size (4000 nodes) limit, and a cut branch says so in the plan's
  `note`. A bare base URL is probed for the usual document locations — that is where
  `http_rest_schema` fits. `http_rest_call` does not fit the operation calls: it
  guesses an auth header and normalizes errors, while these need the full control of
  the caller (path encoding, redirects, per-call credentials).
- `mcp_openapi_operations(spec)` — one row per operation: id, method, path, summary,
  read/write, supported or the reason it is not (cookie parameter, exotic style,
  non-JSON body, …). Parameters are resolved lazily; response schemas are not touched.
- `mcp_openapi_input_schema(spec, method, path)` — the faithful input schema: path,
  query and header parameters plus the JSON or form-urlencoded body flattened into one
  object, with types, enums, formats, required, defaults and descriptions. Name
  clashes resolve predictably (path beats query beats header beats body; the later
  one takes a `<place>_` prefix), and names that are not usable parameter names
  (`from`, `2fa`, `class`, `self`, `kwargs`) take an `arg_` prefix. `readOnly`
  properties are not asked from the agent, and `body_extra` never overrides a named
  or readOnly property. No `$ref` survives. A document `default` stays in the schema
  but is **not sent** — it tells what the server assumes, not what the agent wants;
  an explicit null is sent when the schema allows it, so a field can be cleared.
  `form` and `simple` styles are handled, as is `deepObject` (bracketed keys).

`mcp_openapi_add` — registration and calling:

- `mcp_openapi_add(server, spec, *, base_url, include, upstream_auth=None, writes=(),
  rename=None, destructive=(), timeout=10.0, response_limit=20000, max_bytes=5000000,
  user_agent='clacoto-mcp-openapi')` registers the chosen operations through
  `mcp_tool_add` (same guards, error wrap, annotations) and patches each tool's input
  schema with the document's. Returns `{'registered': [...], 'skipped': [{'name',
  'operation_id', 'method', 'path', 'reason'}]}`. Selection is explicit: `include`
  is required, and a write operation (POST/PUT/PATCH/DELETE) is registered only if
  also named in `writes`, otherwise skipped with a reason. One bad operation never
  breaks the others — anything unexpected becomes a `skipped` entry with a reason.
  Annotations: GET/HEAD are `readOnlyHint`; DELETE, PUT and PATCH are
  `destructiveHint` (they overwrite data), PUT and DELETE are idempotent, and POST
  is destructive only if named in `destructive`; every tool has a title (the
  document's summary, or `METHOD path`). Tool names come from the operationId, or
  from method + path when there is none; they are sanitized to letters, digits, `_`
  and `-`, at most 64 characters, and made unique.
- `upstream_auth` is the only source of upstream credentials: a static string
  (sent as `Bearer`), a `{'header', 'value'}` pair, a `{'headers': {...}}` mapping, or
  a callable receiving `mcp_auth_caller()` (sync or async). The caller's own MCP
  token is never forwarded.

## 4. Security, by construction

- Path parameters are percent-encoded with an empty safe set, and a dot segment is
  refused outright: servers decode `%2e` and normalise `..` away, so `%2e%2e` is not
  an escape at all — `..`, `.`, `a/../b` and the empty value never reach the wire.
  `base_url` must be plain http(s): no userinfo, query or fragment.
- Credential headers (Host, Authorization, Cookie, `*-key`, `*auth*`, …) are dropped
  from the schema and from the call, even if the document lists them as parameters;
  `upstream_auth` headers always win over agent headers.
- The credential is trimmed (a key read from a file ends with a newline); an empty one or
  one with characters a header cannot carry is refused without being quoted. Transport
  errors are named by type only: `httpx` quotes an illegal header whole, key included.
- Redirects are followed only within the same origin, at most three hops.
- Document texts are untrusted: control characters are stripped and lengths capped.
- Results are scrubbed of every form a credential value can wear — the whole header
  value, the token after the scheme, a `Basic` value decoded to user and password,
  URL- and JSON-encoded forms, and dict keys as well as values — then capped whole:
  lists by binary search, nested dicts recursively, never mid-structure, with
  `_truncated` and a note on how to narrow the request. The upstream answer is read
  streamed up to `max_bytes`; a larger JSON answer is an error asking to narrow the
  request, never half a document. The timeout bounds the whole call,
  redirects included. No retries at all; a timeout is a bounded, plain sentence.
  A 401/403 says the **server's** credentials failed — the agent's key was fine.

## 5. Known problems

- `cookie` parameters and `content` parameters are reported unsupported, as are the
  `matrix`, `label`, `spaceDelimited` and `pipeDelimited` styles and any body that has
  no JSON or form media type. `allOf` object parts merge; `oneOf`/`anyOf` bodies stay
  as the schema says (no flattening).
- The `Authorization` header name in `upstream_auth` is sent verbatim — the callable
  form is there for anything fancier (per-caller tokens, signing).
- `mcp_openapi_load` on a base URL uses `http_rest_schema`'s candidate list; a
  document at an unusual path needs its full URL.
- A `deepObject` parameter expands a dict into `name[key]` pairs — nested objects
  deeper than one level go as nested dicts in a JSON body, and as one bracket level
  in a form body.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f7b10210
mcp_openapi   19ae1a7d  unverified
mcp_openapi_add 9dd186a1  unverified
-->
