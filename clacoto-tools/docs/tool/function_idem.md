# function_idem — at most once per idempotency key

> A retried request must not order twice. One key: the first call runs, every duplicate
> within the TTL waits and receives the first answer; a failed call frees the key.

Search: idempotency key run once, duplicate request returns first result, at most once per key with ttl

## 1. Purpose

Any place a client may retry — MCP tools, webhook handlers, job submitters.
`function_idem_run(key, func)` is the rule; `function_idem_guard()` is the same rule as an
MCP server guard keyed by the tool's `idempotency_key` argument (see [mcp_kit](mcp_kit.md)).

## 2. Run it

```python
from clacoto_tools.function_.function_idem import function_idem_run, function_idem_backend_redis

order = function_idem_run(client_key, lambda: place_order(items),
                          backend=function_idem_backend_redis(), ttl_seconds=86400)

# as an MCP guard:
server = mcp_server_new('shop', '1', hosts=['mcp.shop.test'], guards=[function_idem_guard()])
```

## 3. How it works

Memory backend: the first caller holds a dict entry and an event; duplicates block on the
event and return the stored value (any object). Redis backend: `SET NX PX` is the claim —
two workers cannot both win — the answer is published as JSON under the same key, and a
crashed first call deletes its claim so the next one runs instead of waiting forever.
A waiter that outlives `wait_seconds` gets a message naming the key and the way out (retry
later with the same key). The TTL is the promise window: after it, the same key is a new
call.

## 4. Known problems

- **The answer is stored, not derived.** The key protects the *window*, not the truth — do
  not store secrets in it, and size the TTL to the client's retry behaviour.
- **Redis answers must be JSON.** A non-serializable return works in memory but breaks the
  cross-process promise.
- **A crashed first call is retried, not replayed.** If the function side-effected before
  dying, the retry runs again — idempotency deduplicates calls, it cannot undo effects.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          31e824a4
function_idem e4e02309  unverified
-->
