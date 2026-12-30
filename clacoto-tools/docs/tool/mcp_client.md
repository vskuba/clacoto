# MCP HTTP client — handshake, tools list and tools call without a library

> A streamable-HTTP MCP client that performs `initialize`, `notifications/initialized` and one
> `tools/list` or `tools/call`, handling `Mcp-Session-Id` and SSE `data:` lines.

Search: call an mcp server over http, list mcp tools and schemas, mcp streamable http client, call a tool by name without a library

## 1. Purpose

`mcp_client_tools` lists a server's tools with their schemas; `mcp_client_call` calls one tool and
returns its result. Both speak JSON-RPC over HTTP with the MCP handshake and session header, using
only the standard library.

## 2. How to run

```python
from clacoto_tools.mcp_.mcp_client import mcp_client_tools, mcp_client_call

tools = mcp_client_tools('https://example.test/mcp', {'authorization': 'Bearer ...'})
result = mcp_client_call('https://example.test/mcp', 'search', {'q': 'text'},
                         {'authorization': 'Bearer ...'})
```

There is no CLI; the functions are synchronous.

## 3. How it works

Each call first probes `server/discover` for the stateless 2026-07-28 revision. A server that
answers with `supportedVersions` naming it is used statelessly: every request carries the
version in the `MCP-Protocol-Version` header and a `_meta` envelope, plus the `Mcp-Method`
header (and `Mcp-Name` for `tools/call`) the 2026-07-28 Streamable HTTP transport requires —
no `initialize`, no session id. Any other answer falls back to the `initialize` handshake at
2025-06-18, adopting whatever `protocolVersion` the server answers with and sending it back in
the header on later requests; `notifications/initialized` follows only when a session id came
back. `mcp_client_tools` follows `nextCursor` pagination and returns `{'tools': [...]}`; a 401
adds a readable `'error'` naming its `resource_metadata` when present. `mcp_client_call`
returns `structuredContent` directly when sent, `{'error': ...}` for a JSON-RPC error, an
`isError` result or an HTTP status, and the parsed text content otherwise (JSON when it
parses, `{'text': ...}` when not). A `resultType: input_required` result (MRTR) becomes a
readable error — this client does not answer sampling or elicitation. Requests never follow
redirects: a 302 reports its `Location` origin instead, so an `Authorization` header stays on
the endpoint that was asked. Request timeouts are 20 s for the handshake and 30 s for the
call (a caller `timeout` overrides both), response bodies are capped at 1 MB, and SSE replies
are reduced to their `data:` lines.

## 4. Known problems

1. **Some servers do not forward authorization headers upstream.** A "Missing API key" in the
   result is a fact about the server, not a key error; call the same tool over plain REST.
2. **An error is a dictionary, not an exception.** Check `'error' in result` before using the
   value.
3. **The session id is per call.** The client does not keep a connection or session between calls.
4. **A non-JSON tool result** comes back under `'text'`, not as a structured object.
5. **Stateless servers that need input** answer with `input_required`; until this client grows
   elicitation and sampling, that is an error, not a round trip.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          85a3fe0d
mcp_client    dc991802
-->
