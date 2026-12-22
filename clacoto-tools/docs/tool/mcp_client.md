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

Each call sends `initialize` with protocol version `2025-06-18` and client name `clacoto`, reads the
`mcp-session-id` response header, sends `notifications/initialized` when a session id exists, then
sends the requested method. `mcp_client_tools` returns `{'tools': [...]}` with the server's raw
tool objects (name, description, inputSchema). `mcp_client_call` returns the parsed content: JSON
when the text parses, `{'text': ...}` otherwise. For `tools/call`, a top-level JSON-RPC error
becomes `{'error': ...}`, and a result with `isError` becomes `{'error': ...}`; for `tools/list`
an error becomes an empty tool list. Request timeouts are 20 s for the handshake and 30 s for the
call; SSE replies are reduced to their `data:` lines.

## 4. Known problems

1. **Some servers do not forward authorization headers upstream.** A "Missing API key" in the
   result is a fact about the server, not a key error; call the same tool over plain REST.
2. **An error is a dictionary, not an exception.** Check `'error' in result` before using the
   value.
3. **The session id is per call.** The client does not keep a connection or session between calls.
4. **A non-JSON tool result** comes back under `'text'`, not as a structured object.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4ed25cdf
mcp_client    b3e494dc
-->
