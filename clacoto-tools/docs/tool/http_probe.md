# Recon of a foreign API (`http_rest`, `http_watch`, `mcp_client`) — call endpoints, learn a body schema, watch a field, and call an MCP tool

> Call an endpoint with a guessed key header, read a body schema from a validation error, watch a JSON field, and call an MCP tool.

Search: recon a foreign rest api, guess api key header, watch json endpoint field, mcp streamable http call, api body schema from validation error

## 1. What it is for

`http_rest` makes one call and remembers which key header worked per host; it can also walk
openapi candidates to list routes. `http_watch` reads a JSON field and prints a ready-made watch
probe. `mcp_client` is the neighbour for streamable-HTTP MCP tools. The modules hold only the
mechanics of probing; knowledge of a specific API belongs to the project.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_rest call https://api.example/v1/orders --method GET --auth '$API_KEY'
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_rest schema https://api.example
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_watch https://api.example/status --field data.state --expect ready
```

`http_rest call` accepts `--method`, `--body`, `--auth`, and repeated `--header KEY=value`. The
auth value may be a single-quoted `'$NAME'`, taken from the environment so the key does not show in
`ps`.
`http_watch` accepts `--field`, `--expect`, `--timeout`, and `--format json|value`.

## 3. How it is arranged

- `http_rest_call` makes one call. The key header is chosen from `x-api-key` or
  `Authorization: Bearer` and remembered per host for the process. A 400 with zod `issues` turns
  into `{'message', 'missing': {path: expectation}}`; the body skeleton for a repeat call is
  assembled from `missing`.
- `http_rest_schema` walks openapi candidates such as `/api/openapi.json`. A hit gives the
  routes; a miss returns `found: None`.
- `http_watch` is the API twin of `state_watch`: it returns `{value_of, probe}`, and the probe is
  a ready watcher command.
- `mcp_client_tools` and `mcp_client_call` use streamable HTTP: `initialize`, then
  `Mcp-Session-Id`, then `notifications/initialized`, then `tools/*`. SSE `data:` lines are
  parsed; a tool error is returned as `{'error': ...}` without an exception.

## 4. Worked example

Probe a new API: first try the openapi candidates, then make a call with the key from the
environment and inspect the error skeleton:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_rest schema https://api.example
PYTHONPATH=clacoto-tools python -m clacoto_tools.http_.http_rest call https://api.example/v1/orders --auth '$API_KEY' --body '{}'
```

A validation error lists the missing paths and their expected types. Build the next body from
that skeleton instead of guessing field names.

## 5. Pitfalls

- An MCP server may require its own header and may not pass the key upstream. A "Missing API key"
  result is about the server; in that case call the same tool over honest REST.
- `x-api-key` is not a dogma. Foreign APIs use a prefix, no prefix, or Bearer. The module guesses
  over candidates.
- `http_rest` keeps the module singleton `_http_rest_tried` of tried headers; it lives until the
  process ends. A long-lived import can retain a guess across unrelated hosts if the host key is
  reused.
- `http_watch --expect` returns 0 only when the value matches; a timeout is exit 1, not an
  exception.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c74b2f41
http_rest     3251178d  unverified
http_watch    a1a20433  unverified
-->
