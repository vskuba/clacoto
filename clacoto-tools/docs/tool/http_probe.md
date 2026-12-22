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
`ps`; a `$NAME` that is not set reads as no key at all. `--body` is JSON or the run stops with a
line about the body and exit 1. `http_watch` accepts `--field`, `--header KEY=value`, `--expect`,
`--timeout` (15 seconds), and `--format json|value`; `json` prints the whole answer including
`probe`, `value` prints the single value. Both exit 0 on a good outcome and 1 on a refusal; with
`--expect` the comparison is textual, against `str(value_of)`, and the code says matched or not.

## 3. How it is arranged

- `http_rest_call` makes one call, twenty seconds apiece. The key header is tried as `x-api-key`,
  then `Authorization: Bearer`, and the one that worked is remembered per host — the host key
  includes the port, and a later success without a key clears the guess. A 401 moves to the next
  candidate; a 401 from every candidate returns the last answer with the header named in words. Any
  other error status comes back at once with `message` and, on a 400 carrying zod `issues`,
  `missing: {path: expectation}` plus the first 400 characters of the raw body; the body skeleton
  for a repeat call is assembled from `missing`. A success body that is not JSON arrives as bytes.
- `http_rest_schema` walks five openapi candidates — `/api/openapi.json`, `/openapi.json`,
  `/api/docs-json`, `/swagger.json`, `/v1/openapi.json`. A hit gives `found` as that candidate's
  full address and `routes` as `GET /path` lines taken from `paths`; a miss gives `found: None` and
  an empty list.
- `http_watch` is the API twin of `state_watch`: it returns `{value_of, probe}`, and the probe is a
  ready watcher command ending in `--format value`. The path is dot-separated, and a numeric joint
  indexes a list (`items.0.state`, negatives allowed).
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
- `http_rest` keeps the module singleton `_http_rest_tried` of headers by host; it lives until the
  process ends. The guess belongs to one host and port, so another host never inherits it, but a
  successful key-less call writes an empty guess and the next call with a key starts guessing again.
- An address without a scheme is not repaired. It answers in words — `ok: False`, `status: 0`,
  `no scheme in the address …: expected https://host/...` — instead of raising.
- A `--header` written without `=` stops with a message about the body not parsing as JSON. The body
  is fine; the header line is what has nothing to split on.
- `http_watch --expect` returns 0 only when the value matches; a timeout is exit 1, not an
  exception. Without `--expect` the code is 1 whenever the answer carries `error`. A field that
  exists but holds JSON `null` is reported as `no field …`, the same words as a vanished one.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          089cb9d2
http_rest     3251178d
http_watch    a1a20433
-->
