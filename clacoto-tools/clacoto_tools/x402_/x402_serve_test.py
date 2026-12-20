"""x402_serve tests: the paywall embeds into a real FastAPI pipeline without a live x402 SDK or network.

The x402 SDK is replaced with fake modules (it is absent from the environment and live on the market), while
the starlette mechanics are real: the middleware must sit in the stack, kill the request before the
handler when unpaid, and let it through when paid.
"""
import asyncio
import runpy
import sys
import types

import pytest

import clacoto_tools.x402_.x402_serve as serve


ROUTES = {'GET /data': {'accepts': {'scheme': 'exact', 'payTo': '0xdead',
                                    'price': '$0.01', 'network': 'eip155:84532'}}}


# ————— wrap wiring —————

def test_wrap_attaches_paywall_middleware_and_returns_same_app(monkeypatch):
    """The app returned is the same one, and the challenge's BaseHTTPMiddleware wrapper is in the stack."""
    _install_fake_x402(monkeypatch)
    app = FastAPI()
    wrapped = serve.x402_serve_wrap(app, ROUTES)
    assert wrapped is app
    entries = [e for e in app.user_middleware
               if isinstance(e.cls, type) and issubclass(e.cls, BaseHTTPMiddleware)]
    assert len(entries) == 1
    assert entries[0].cls.__name__ == '_X402Paywall'


def test_wrap_builds_facilitator_server_and_registers_exact_once(monkeypatch):
    """Build order: facilitator → resource server on it → exact-EVM on the server."""
    log = _install_fake_x402(monkeypatch)
    serve.x402_serve_wrap(FastAPI(), ROUTES)
    steps = [step[0] for step in log]
    assert steps == ['client', 'server', 'register', 'mw']
    client = log[0][1]
    server = log[1][1]
    assert server.client is client, 'the server must be built on the same facilitator client'
    assert log[2][1] is server, 'exact-EVM is registered on the same server'


def test_wrap_passes_routes_dict_to_payment_middleware_by_identity(monkeypatch):
    """routes reach the middleware as the same object — nobody rewrote them on the fly."""
    log = _install_fake_x402(monkeypatch)
    serve.x402_serve_wrap(FastAPI(), ROUTES)
    mw_step = [step for step in log if step[0] == 'mw'][0]
    assert mw_step[1] is ROUTES
    assert mw_step[2] is log[1][1]


def test_dispatch_returns_middleware_verdict_and_does_not_call_handler(monkeypatch):
    """dispatch is only `await mw(request, call_next)`: the middleware's verdict goes out
    as is, the handler runs solely by mw's decision, never by default."""
    seen = {}
    verdict = object()

    async def fake_mw(request, call_next):
        seen['request'] = request
        seen['call_next'] = call_next
        return verdict

    _install_fake_x402(monkeypatch, middleware=fake_mw)
    app = FastAPI()
    serve.x402_serve_wrap(app, ROUTES)
    paywall_cls = next(e.cls for e in app.user_middleware
                       if e.cls.__name__ == '_X402Paywall')
    instance = paywall_cls(app=None)
    request, call_next = object(), object()
    out = asyncio.run(instance.dispatch(request, call_next))
    assert out is verdict, 'the middleware response must go out unaltered'
    assert seen['request'] is request and seen['call_next'] is call_next


# ————— behaviour in the real starlette pipeline —————

def test_unpaid_request_gets_402_and_handler_never_runs(monkeypatch):
    """Unpaid — 402 with the middleware's payment-required header, the route untouched."""
    async def block(request, call_next):
        return Response(status_code=402,
                        headers={'payment-required': 'eyJleHBlY3RzIjoidXMifQ=='})

    app, hit = _paywalled_app(monkeypatch, middleware=block)
    with TestClient(app) as client:
        resp = client.get('/data')
    assert resp.status_code == 402
    assert 'payment-required' in resp.headers
    assert hit == [], 'an unpaid request must never reach the handler'


def test_paid_request_passes_through_to_handler(monkeypatch):
    """Paid, the middleware calls call_next — the handler answers as usual."""
    async def let_pass(request, call_next):
        return await call_next(request)

    app, hit = _paywalled_app(monkeypatch, middleware=let_pass)
    with TestClient(app) as client:
        resp = client.get('/data')
    assert resp.status_code == 200
    assert resp.json() == {'downloads': 42}
    assert hit == [1]


def test_demo_listens_on_loopback_with_custom_port(monkeypatch):
    """Demo: uvicorn is called on 127.0.0.1 with the given port, the app already has the paywall."""
    _install_fake_x402(monkeypatch)
    captured = _stub_uvicorn(monkeypatch)
    serve.x402_serve_demo(port=7777)
    assert captured['host'] == '127.0.0.1'
    assert captured['port'] == 7777
    assert captured['app'] is not None
    assert any(e.cls.__name__ == '_X402Paywall' for e in captured['app'].user_middleware)


def test_cli_default_port_is_8137(monkeypatch):
    """`python -m x402_.x402_serve demo` without --port — 8137, as in the docstring."""
    _install_fake_x402(monkeypatch)
    captured = _stub_uvicorn(monkeypatch)
    _run_cli(monkeypatch, ['x402_serve', 'demo'])
    assert captured['port'] == 8137


def test_cli_rejects_unknown_command(monkeypatch):
    """The only command is demo; anything else makes argparse exit with an error."""
    with pytest.raises(SystemExit):
        _run_cli(monkeypatch, ['x402_serve', 'charge'])


@pytest.fixture(autouse=True, scope='module')
def _fastapi_modules():
    """fastapi (~60 MB RSS, logfire and requests behind it) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all workers
    at once. With `--dist loadfile` only the worker that owns this file pays."""
    global FastAPI, TestClient, BaseHTTPMiddleware, Response
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import Response
    yield


# ————— fake x402 SDK —————

def _install_fake_x402(monkeypatch, middleware=None):
    """Replace every x402 module: the return value is a call log in stack-build order.

    `middleware` — what payment_middleware returns instead of the live implementation (a stub
    marker by default); if None, the test checks only the wiring, not the pipeline behaviour.
    """
    log = []

    def facilitator_client(*args, **kwargs):
        client = types.SimpleNamespace(kind='facilitator')
        log.append(('client', client))
        return client

    def resource_server(client):
        server = types.SimpleNamespace(kind='server', client=client)
        log.append(('server', server))
        return server

    def register_exact(srv):
        log.append(('register', srv))

    def payment_middleware(routes, srv):
        log.append(('mw', routes, srv))
        return middleware if middleware is not None else _marker_middleware

    def _marker_middleware(request, call_next):
        return 'not-a-real-response'

    mods = {
        'x402': types.ModuleType('x402'),
        'x402.server': types.ModuleType('x402.server'),
        'x402.http': types.ModuleType('x402.http'),
        'x402.http.middleware': types.ModuleType('x402.http.middleware'),
        'x402.http.middleware.fastapi': types.ModuleType('x402.http.middleware.fastapi'),
        'x402.mechanisms': types.ModuleType('x402.mechanisms'),
        'x402.mechanisms.evm': types.ModuleType('x402.mechanisms.evm'),
        'x402.mechanisms.evm.exact': types.ModuleType('x402.mechanisms.evm.exact'),
        'x402.mechanisms.evm.exact.register': types.ModuleType('x402.mechanisms.evm.exact.register'),
    }
    mods['x402.server'].x402ResourceServer = resource_server
    mods['x402.http'].HTTPFacilitatorClient = facilitator_client
    mods['x402.http.middleware.fastapi'].payment_middleware = payment_middleware
    mods['x402.mechanisms.evm.exact.register'].register_exact_evm_server = register_exact
    for name in ('server', 'http', 'mechanisms'):
        setattr(mods['x402'], name, mods[f'x402.{name}'])
    mods['x402.http'].middleware = mods['x402.http.middleware']
    mods['x402.http.middleware'].fastapi = mods['x402.http.middleware.fastapi']
    for name in ('evm',):
        setattr(mods['x402.mechanisms'], name, mods[f'x402.mechanisms.{name}'])
    mods['x402.mechanisms.evm'].exact = mods['x402.mechanisms.evm.exact']
    mods['x402.mechanisms.evm.exact'].register = mods['x402.mechanisms.evm.exact.register']
    for name, mod in mods.items():
        monkeypatch.setitem(sys.modules, name, mod)
    return log


def _paywalled_app(monkeypatch, middleware):
    """A real FastAPI app with one route, wrapped in a paywall over the fake SDK."""
    _install_fake_x402(monkeypatch, middleware=middleware)
    hit = []
    app = FastAPI()

    @app.get('/data')
    async def data():
        hit.append(1)
        return {'downloads': 42}

    wrapped = serve.x402_serve_wrap(app, ROUTES)
    assert wrapped is app, 'wrap must return the same app'
    return app, hit


# ————— demo and CLI —————

def _stub_uvicorn(monkeypatch):
    captured = {}

    def fake_run(app, host=None, port=None, log_level=None):
        captured.update(app=app, host=host, port=port, log_level=log_level)

    import uvicorn
    monkeypatch.setattr(uvicorn, 'run', fake_run)
    return captured


def _run_cli(monkeypatch, argv):
    """`python -m x402_.x402_serve ...` inside the process: the __main__ branch runs afresh,
    the live SDK is untouched — it is replaced in sys.modules."""
    monkeypatch.delitem(sys.modules, 'clacoto_tools.x402_.x402_serve', raising=False)
    monkeypatch.setattr(sys, 'argv', argv)
    runpy.run_module('clacoto_tools.x402_.x402_serve', run_name='__main__')
