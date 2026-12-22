"""x402: a paid 402 challenge on FastAPI routes — selling data to agents.

Search: sell data to agents with a paid 402 challenge, x402 on fastapi routes, payment-required header payload
Documentation: x402_serve

Put a paid layer over an already assembled app: unpaid — 402 with a
`payment-required` header and a requirement payload; paid — the handler. The
mediator (facilitator) is the public x402.org, the network is the Base Sepolia
testnet.

⚠ network in routes — the canonical id (`eip155:84532`), not "base": the public
  facilitator serves no mainnet and stays silently mute about foreign networks;
⚠ price — a money string ("$0.01"), not a float: a float is parsed as dollars
  and cents by its own formula, a string is exact;
⚠ the routes key — "GET /path" as one string (method + space + path); the path
  is matched against the router's raw_path.
"""

from __future__ import annotations


def x402_serve_wrap(app, routes: dict) -> object:
    """Protect FastAPI application routes with a paid 402 challenge (x402 v2).

    Search: protect fastapi routes with 402 payment challenge, put a paid layer over an app, x402 facilitator routes

    routes — {"METHOD /path": {'accepts': {'scheme': 'exact', 'payTo': '0x…',
    'price': '$0.01', 'network': 'eip155:84532'}}}; returns the same app.
    """
    from x402.server import x402ResourceServer
    from x402.http import HTTPFacilitatorClient
    from x402.http.middleware.fastapi import payment_middleware
    from x402.mechanisms.evm.exact.register import register_exact_evm_server
    from starlette.middleware.base import BaseHTTPMiddleware

    server = x402ResourceServer(HTTPFacilitatorClient())
    register_exact_evm_server(server)
    mw = payment_middleware(routes, server)

    class _X402Paywall(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            return await mw(request, call_next)

    app.add_middleware(_X402Paywall)
    return app


def x402_serve_demo(port: int = 8137) -> None:
    """Start a demo service with one paid route — check the track live.

    Search: start a demo service with a paid route, check the 402 track live, x402 demo server

    CLI: `python -m x402_.x402_serve demo [--port N]`; unpaid, GET returns 402
    with `payment-required` — that itself proves the stack is alive.
    """
    import uvicorn
    from fastapi import FastAPI

    app = FastAPI()

    @app.get('/npm/downloads')
    async def downloads(pkg: str = 'react'):
        import urllib.request, json as _json
        with urllib.request.urlopen(
            f'https://api.npmjs.org/downloads/point/last-week/{pkg}', timeout=15
        ) as r:
            return _json.load(r)

    app = x402_serve_wrap(app, {
        'GET /npm/downloads': {'accepts': {
            'scheme': 'exact',
            'payTo': '0x90B095ECF809F56ebF16327224c0276948cfb1bc',
            'price': '$0.01', 'network': 'eip155:84532'}},
    })
    uvicorn.run(app, host='127.0.0.1', port=port, log_level='warning')


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser(prog='x402_serve')
    p.add_argument('cmd', choices=['demo'])
    p.add_argument('--port', type=int, default=8137)
    a = p.parse_args()
    {'demo': x402_serve_demo}[a.cmd](a.port)
