# x402: a paid 402-challenge onto FastAPI routes (`x402_serve`)

Why: you sell data to agents — you sell an HTTP, not a promise; an unpaid GET
is obliged to answer 402 with a payment requirement, a paid one — with a route's body.

## The device

- `x402_serve_wrap(app, routes)` — lazily raises an `x402` (server + facilitator
  + exact/EVM-scheme), hangs a middleware onto an app; routes — "METHOD /path" → accepts.
- `x402_serve_demo(port)` — a live test of the track: one paid route, unpaid → 402.

## Pitfalls

- a `network` — a canonical id (`eip155:84532`), not a "base": a public x402.org facilitator
  is a testnet, does not serve a mainnet; a foreign network → "no supported payment
  kinds loaded".
- a `price` — a string of money ("$0.01"): a float is parsed differently, a string is exact.
- `accepts` — camelCase (`payTo`), not a snake_case: the pydantic aliases are someone else's.
- schemes: without a `register_exact_evm_server(server)` a middleware will rise, but
  will die on the very first protected query ("No scheme implementation registered").

## Check

A single import is little (lazy imports do not check an `x402`): a `python -m
x402_.x402_serve demo` + a curl without a payment → 402 with a `payment-required`.
