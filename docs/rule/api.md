# API Rules — the endpoint contract

> The response format and the error format are the same across the whole API. Routers are
> split by entity. Everything that arrives from the request is hostile until validated.

Search: response format across the api, error format detail, router split by entity, input validation in handlers, new endpoint checklist

## 1. Response format

Pick **one** style and keep it across the whole API:

```json
// named keys — preferred: the response is self-documenting
{"task": {...}}
{"tasks": [...], "total": 42}

// generic key — allowed, but less readable
{"result": {...}}
```

If a project historically has both generations — **new endpoints are written in the new
style**, and old ones are not rewritten without need. But the fact that two styles exist must
be documented in the project docs, otherwise the frontend guesses every time.

A list always returns an object, not a bare array: an array has nowhere to add (`total`,
`cursor`) without a breaking change.

## 2. Error format

One format for all errors:

```json
{"detail": "A message a human can understand"}
```

- **the status code carries meaning**: 400 — bad input, 401 — not authenticated, 403 — no
  permission, 404 — no such object, 409 — state conflict, 5xx — our fault
- 200 with `{"success": false}` — **not an API error**, but an operation result; only places
  where the caller must continue working answer this way (see [llm tool](llm_tool.md))
- the error text is for a human; **do not expose tracebacks, SQL or file paths outward**
- full diagnostics go to the log, a brief formulation goes into the response

## 3. Router split

One file — one responsibility, as in the rest of the code:

| File | Contents |
|------|-----------|
| `<entity>.py` | CRUD of the entity |
| `<entity>_<operation>.py` | operations/pipelines over it |

Routes that serve **HTML pages** live separately from routes that serve **JSON** — they have a
different audience, different authorization and different error formats.

Handler function names follow the prefix rule from [code](code.md) §2.2.

## 4. Input validation

1. **Types and required-ness** — by a schema, not `if` in the handler body.
2. **Everything that goes into SQL** — only through query parameters; no concatenation.
3. **Everything that goes into a file path** — check for `/` and `..`, allow only the
   expected extension.
4. **Everything that goes into a shell** — an argument list, not a string.
5. **Fields the role has no right to write** — cut them off before the `UPDATE` (see
   [auth](auth.md)).
6. **Identifiers from the request** — check they belong to the current user, not just that
   they exist.

## 5. New endpoint checklist

1. Method and statuses match the semantics (create → 201, delete → 204 or 200).
2. Permission check — in the route declaration.
3. Input schema is described; boundaries checked (empty string, zero, negative, huge).
4. Response in the common format; error — `{"detail": ...}`.
5. Mutating operations are idempotent where possible (a repeated call does not duplicate).
6. A long operation does not hold the HTTP connection: queueing + a separate status.
7. Project documentation updated with a description of the contract.

## 6. Pitfalls

1. **Mixing two response formats** in one API — the frontend grows branches
2. **List returned as a bare array** — adding pagination becomes a breaking change
3. **Traceback in `detail`** — leaking internals outward
4. **200 on an error** — the client cannot tell success from failure
5. **Checking `id` exists without checking the owner** — someone else's data via a direct
   link
6. **Long operation done synchronously** — proxy timeout, repeated requests, duplicated work

## 7. Why

One response shape and one error shape let a client parse every endpoint without a special case; validation at the edge keeps hostile input out of the domain.

## 8. Example

❌ One route returns `{"error": "bad"}` and another returns `{"detail": "bad"}`.
✅ Both routes return the same error envelope, and the handler rejects a missing field before it touches the database.
