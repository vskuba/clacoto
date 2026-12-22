# x402 — a paid 402-challenge onto FastAPI routes

> A FastAPI route can charge for data with an HTTP 402 challenge; an unpaid request gets the
> requirement, a paid one gets the body.

Search: sell data to agents with a 402, x402 challenge on fastapi, payment-required header, paid route demo

## 1. Purpose

You sell data to agents as an HTTP endpoint, not a promise. An unpaid GET answers 402 with a
payment requirement; a paid one returns the route's body. `x402_serve` attaches that middleware
to a FastAPI app.

## 2. Commands

```bash
python3 -m clacoto_tools.x402_.x402_serve demo
curl -i http://127.0.0.1:<port>/paid
```

```python
from clacoto_tools.x402_.x402_serve import x402_serve_wrap, x402_serve_demo

x402_serve_wrap(app, {'GET /paid': accepts})
x402_serve_demo(port)
```

## 3. How it works

`x402_serve_wrap(app, routes)` lazily raises an `x402` server with a facilitator and the
exact/EVM scheme and hangs the middleware onto the app. `routes` maps `"METHOD /path"` to the
accepted payment requirements. `x402_serve_demo(port)` starts one paid route: an unpaid request
gets 402, a paid one gets the body.

## 4. Known problems

- **`network` is a canonical id** (`eip155:84532`), not a name like "base": a public x402.org
  facilitator is a testnet and does not serve mainnet; a foreign network gives "no supported
  payment kinds loaded".
- **`price` is a money string** ("$0.01"); a float is parsed differently.
- **`accepts` is camelCase** (`payTo`), not snake_case; the pydantic aliases belong to the
  protocol.
- **Without `register_exact_evm_server(server)`** the middleware rises but dies on the first
  protected query with "No scheme implementation registered".

<!-- docs_lint:synced — written by docs_lint, do not edit
page          55e90b37
x402_serve    5bb830bb  unverified
-->
