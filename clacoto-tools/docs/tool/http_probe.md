# Recon of a foreign API (`http_rest`, `http_watch`, `mcp_client`)

> One cycle for all projects: call an endpoint with a guessed key header, read
> the schema out of a zod error, watch a field of a JSON endpoint, call an MCP tool.
> Knowledge of a specific API (which fields, which endpoints) does not get into the modules —
> only the "poke and read" mechanics.

## How it is arranged

- `http_rest_call` — one call; the key header is picked from
  `x-api-key`/`Authorization: Bearer` and remembered per host (a module dict
  — lives until the process ends); a 400 with zod `issues` turns into
  `{'message', 'missing': {path: expectation}}` — the body skeleton for a repeat
  call is assembled from `missing`.
- `http_rest_schema` — a walk over openapi candidates (`/api/openapi.json`, …):
  found — it gives the `routes` list, not — honestly `found: None`.
- `http_watch` — the `state_watch` twin for APIs: `{value_of, probe}`; the probe is
  a ready watcher command, like the database one's.
- `mcp_client_tools` / `mcp_client_call` — streamable-HTTP: `initialize` →
  `Mcp-Session-Id` → `notifications/initialized` → `tools/*`, parsing SSE
  `data:` lines, a tool error — `{'error': …}` without an exception.

## Pitfalls

- An MCP server is obliged to accept the key with **its own** header and is not obliged to pass
  it upstream: a "Missing API key" from the result — about the server, an honest REST
  is closer.
- `x-api-key` does not live in a dogma: in foreign APIs it is sometimes with a prefix, sometimes without, sometimes
  a Bearer altogether — hence the guessing over candidates.
- `_http_rest_tried` — a module singleton; a long import will double the cache.
