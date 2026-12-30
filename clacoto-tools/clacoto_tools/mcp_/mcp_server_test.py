"""Checks for mcp_server: what the constructor remembers, how the mount rewires the host app, stdio preflight."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import logging

import pytest
from fastapi import FastAPI
from starlette.routing import Mount
from starlette.testclient import TestClient

import clacoto_tools.mcp_.mcp_server as mod
from clacoto_tools.mcp_.mcp_auth import mcp_auth_verifier_new
from clacoto_tools.mcp_.mcp_error import McpToolError
from clacoto_tools.mcp_.mcp_server import MCP_SERVER_OPTIONS, mcp_server_mount, mcp_server_new, mcp_server_stdio


def test_new_carries_identity_and_options():
    """Name, version and instructions reach the server; hosts and verifier are remembered for later."""
    verifier = mcp_auth_verifier_new(lambda key: None)

    server = mcp_server_new('orders', '2.1', instructions='Call list before create.',
                            hosts=['mcp.example.test'], verifier=verifier)

    assert (server.name, server.version, server.instructions) == ('orders', '2.1',
                                                                 'Call list before create.')
    options = MCP_SERVER_OPTIONS[server]
    assert options['verifier'] is verifier
    security = options['security']
    assert security.enable_dns_rebinding_protection is True
    # The SDK only matches `host:*` against a Host header that carries a port; a plain
    # `Host: mcp.example.test` needs the bare entry too — that is the 421 trap.
    assert 'mcp.example.test' in security.allowed_hosts
    assert 'mcp.example.test:*' in security.allowed_hosts


def test_new_refuses_verifier_without_hosts():
    """A keyed server that never named its hosts is a bug waiting to 421 — refused at construction."""
    with pytest.raises(ValueError, match='must name its hosts'):
        mcp_server_new('orders', '2.1', verifier=mcp_auth_verifier_new(lambda key: None))


def test_new_anonymous_without_hosts_stays_permissive():
    """Local/dev servers without a verifier may omit hosts — nothing to guard yet."""
    server = mcp_server_new('orders', '2.1')

    assert MCP_SERVER_OPTIONS[server]['security'] is None
    assert MCP_SERVER_OPTIONS[server]['guards'] == []


def test_new_stores_guards_for_mcp_tool_add():
    """Guard callables travel with the server object, in the order they were listed."""
    marker = lambda name, fn: fn  # noqa: E731

    server = mcp_server_new('orders', '2.1', guards=[marker])

    assert MCP_SERVER_OPTIONS[server]['guards'] == [marker]


def test_new_pairs_verifier_with_auth_settings():
    """A verifier alone 401s every request in the SDK; `mcp_server_new` must also pass `auth`."""
    server = mcp_server_new('orders', '2.1', hosts=['mcp.example.test'],
                            verifier=mcp_auth_verifier_new(lambda key: None))

    auth = server.settings.auth
    assert auth is not None and server._token_verifier is not None
    assert str(auth.issuer_url).startswith('https://mcp.example.test')


def test_new_verifier_respects_issuer_and_resource_urls():
    """`issuer_url` / `resource_url` win over the https://host/ default (localhost HTTP keeps its port)."""
    server = mcp_server_new('orders', '2.1', hosts=['127.0.0.1'],
                            verifier=mcp_auth_verifier_new(lambda key: None),
                            issuer_url='http://127.0.0.1:8899',
                            resource_url='http://127.0.0.1:8899/mcp')
    auth = server.settings.auth
    assert str(auth.issuer_url) == 'http://127.0.0.1:8899/'
    assert str(auth.resource_server_url) == 'http://127.0.0.1:8899/mcp'
    # An API key names no resource, so the SDK's audience check would refuse every key.
    assert auth.validate_token_resource is False


def test_foreign_token_verifier_keeps_the_audience_check():
    """Any verifier that is not our API-key one may carry OAuth tokens: their resource stays checked."""
    class _JwtVerifier:
        async def verify_token(self, token):
            return None

    server = mcp_server_new('orders', '2.1', hosts=['127.0.0.1'], verifier=_JwtVerifier(),
                            resource_url='https://127.0.0.1/mcp')

    assert server.settings.auth.validate_token_resource is True


def test_mount_adds_the_endpoint_and_chains_the_lifespan():
    """The host keeps its routes, gains the `/mcp` one, and its lifespan now also runs the session manager."""
    server = mcp_server_new('orders', '2.1')
    app = FastAPI()

    @app.get('/ping')
    def ping():
        return {'ok': True}

    original = app.router.lifespan_context
    mcp_server_mount(app, server)

    assert app.router.lifespan_context is not original
    assert any(isinstance(route, Mount) for route in app.routes)

    with TestClient(app) as client:
        assert client.get('/ping').json() == {'ok': True}


def test_mounted_endpoint_serves_the_handshake():
    """Inside the host lifespan the mounted `/mcp` answers `initialize` — without it the manager is dead."""
    server = mcp_server_new('orders', '2.1')
    app = FastAPI()
    mcp_server_mount(app, server)
    body = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
            'params': {'protocolVersion': '2025-11-25',
                       'clientInfo': {'name': 'probe', 'version': '1'}, 'capabilities': {}}}
    headers = {'content-type': 'application/json', 'accept': 'application/json, text/event-stream'}

    with TestClient(app) as client:
        ok = client.post('/mcp', json=body, headers=headers)
    outside = TestClient(app, raise_server_exceptions=False)  # not entered: lifespan never ran

    assert ok.status_code == 200
    assert ok.headers.get('mcp-session-id')
    assert outside.post('/mcp', json=body, headers=headers).status_code == 500


def test_stdio_moves_stdout_logs_to_stderr():
    """A stdout stream handler on the root logger is redirected — stdout must carry protocol frames only."""
    handler = logging.StreamHandler(sys.stdout)
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        mod._logs_to_stderr()
        assert handler.stream is sys.stderr
    finally:
        root.removeHandler(handler)


def test_stdio_logs_in_from_env_before_serving(monkeypatch):
    """The configured env key is checked first; the server's stdio loop is entered after it passes."""
    monkeypatch.setenv('DEMO_MCP_KEY', 'k-1')
    calls = []
    server = mcp_server_new('orders', '2.1', hosts=['mcp.example.test'],
                            verifier=mcp_auth_verifier_new({'k-1': {'id': 'owner'}}.get,
                                                           env_name='DEMO_MCP_KEY'))
    monkeypatch.setattr(server, 'run_stdio_async', _recorder(calls))

    mcp_server_stdio(server)

    assert calls == ['stdio']


def test_stdio_refuses_unknown_key(monkeypatch):
    """No valid key in the environment: the launcher hears what to set, and nothing is served."""
    monkeypatch.setenv('DEMO_MCP_KEY', 'forged')
    calls = []
    server = mcp_server_new('orders', '2.1', hosts=['mcp.example.test'],
                            verifier=mcp_auth_verifier_new(lambda key: None, env_name='DEMO_MCP_KEY'))
    monkeypatch.setattr(server, 'run_stdio_async', _recorder(calls))

    with pytest.raises(McpToolError, match='valid API key'):
        mcp_server_stdio(server)

    assert calls == []


_INITIALIZE = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
    'protocolVersion': '2025-11-25', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '1'}}}


@pytest.mark.parametrize('resource_url', [None, 'https://testserver/mcp'])
def test_api_key_works_with_and_without_resource_url(resource_url):
    """An API key names no resource (RFC 8707 is OAuth's), so `resource_url` must not lock it out."""
    server = mcp_server_new('orders', '2.1', hosts=['testserver'], resource_url=resource_url,
                            verifier=mcp_auth_verifier_new(lambda key: {'id': 'u1'} if key == 'good' else None))
    app = FastAPI()
    mcp_server_mount(app, server)

    with TestClient(app) as client:
        codes = [client.post('/mcp', json=_INITIALIZE, headers={
            'accept': 'application/json, text/event-stream', 'authorization': f'Bearer {key}'}).status_code
            for key in ('good', 'forged')]

    assert codes == [200, 401]


@pytest.mark.parametrize('issuer', ['https://testserver', 'https://testserver/auth'])
def test_resource_metadata_names_the_provider_issuer_exactly(issuer):
    """Clients compare issuers as strings: a slash added to an issuer with a path breaks discovery."""
    from clacoto_tools.oauth_.oauth_provider import oauth_provider_new
    from clacoto_tools.oauth_.oauth_store import oauth_store_new_memory
    provider = oauth_provider_new(issuer, oauth_store_new_memory(), allowed_scopes=['read'])
    server = mcp_server_new('orders', '2.1', hosts=['testserver'], oauth_provider=provider,
                            issuer_url=issuer, resource_url='https://testserver/mcp', scopes=['read'])
    app = FastAPI()
    mcp_server_mount(app, server)

    with TestClient(app) as client:
        document = client.get('/.well-known/oauth-protected-resource/mcp').json()

    assert document['authorization_servers'] == [provider.issuer_canonical]


# ── implementation details ──

def _recorder(calls: list):
    """A stand-in `run_stdio_async` that records the call instead of serving a pipe."""
    async def _run():
        calls.append('stdio')
    return _run
