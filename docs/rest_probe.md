# Reconnaissance of someone else's API (`http_rest`, `http_watch`, `mcp_client`)

> One cycle for all projects: call a handler with a guessed key header, read
> a schema out of a zod error, guard a field of a JSON endpoint, call an MCP tool.
> Knowledge about a concrete API (which fields, which handlers) does not ride into the modules —
> only the mechanics of "poke and read".

## How it is built

- `http_rest_call` — one call; a key header is picked from
  `x-api-key`/`Authorization: Bearer` and remembered per host (a module dict
  — lives until the end of a process); a 400 with zod `issues` turns into
  a `{'message', 'missing': {path: expectation}}` — a body's skeleton for a repeated
  call is assembled from `missing`.
- `http_rest_schema` — a walk of openapi candidates (`/api/openapi.json`, …):
  if found — it gives a list of `routes`, if not — an honest `found: None`.
- `http_watch` — a twin of `state_watch` for an API: `{value_of, probe}`; a probe —
  a ready guard command, as a database's.
- `mcp_client_tools` / `mcp_client_call` — streamable-HTTP: `initialize` →
  `Mcp-Session-Id` → `notifications/initialized` → `tools/*`, a parsing of SSE
  `data:` lines, a tool's error — an `{'error': …}` without an exception.

## Rakes

- An MCP server is obliged to accept a key by **its own** header and is not obliged to pass it
  through onward: a "Missing API key" from a result — is about the server, an honest REST
  is closer.
- An `x-api-key` does not live in a dogma: at someone else's APIs it is now with a prefix, now without, now
  a Bearer altogether — hence the guessing over candidates.
- `_http_rest_tried` — a module singleton; a long import will double the cache.