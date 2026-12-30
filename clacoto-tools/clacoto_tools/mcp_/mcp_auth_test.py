"""Checks for mcp_auth: key to token, stdio login from the environment, header normalization — no network."""
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import asyncio

import pytest

import clacoto_tools.mcp_.mcp_auth as mod
from clacoto_tools.mcp_.mcp_auth import (MCP_AUTH_KEY_PREFIX, McpApiKeyVerifier, mcp_auth_caller,
                                        mcp_auth_http_wrap, mcp_auth_key_hash, mcp_auth_key_new,
                                        mcp_auth_lookup_hashed, mcp_auth_stdio_login,
                                        mcp_auth_verifier_new)
from clacoto_tools.mcp_.mcp_error import McpToolError

KEYS = {'k-1': {'id': 'owner-1', 'name': 'Igor', 'scopes': ['read', 'write']},
        'k-2': {'id': 'guest'}}


def test_sync_lookup_runs_off_the_event_loop():
    """A plain (blocking) lookup is threaded, not awaited on the loop: another thread answers."""
    import threading
    where = []

    def blocking(key):
        where.append(threading.current_thread().name)
        return {'id': 'slow-sql'} if key == 'ok' else None

    caller = asyncio.run(mcp_auth_verifier_new(blocking).acaller('ok'))

    assert caller == {'id': 'slow-sql'}
    assert where and where[0] != threading.main_thread().name


def test_async_lookup_is_awaited():
    """A coroutine-function lookup is awaited in place, not run in a thread."""
    async def fetch(key):
        await asyncio.sleep(0)
        return {'id': 'coro'} if key == 'good' else None

    verifier = mcp_auth_verifier_new(fetch)

    assert asyncio.run(verifier.verify_token('good')) is not None
    assert asyncio.run(verifier.verify_token('bad')) is None


def test_async_lookup_stdio_login_before_any_loop(monkeypatch):
    """Stdio login runs with no loop up: the async lookup is run just for the key check."""
    import contextvars

    async def fetch(key):
        return {'id': 'coro'} if key == 'k-1' else None

    monkeypatch.setenv('DEMO_MCP_KEY', 'k-1')
    verifier = McpApiKeyVerifier(fetch, env_name='DEMO_MCP_KEY')
    run = contextvars.copy_context().run  # the bound caller must not leak into later tests

    assert run(mcp_auth_stdio_login, verifier) == {'id': 'coro'}


def test_key_new_pair_is_prefix_plus_hash():
    """`mcp_auth_key_new` returns (plaintext with the mk_live prefix, its sha-256) — nothing stored."""
    plain, digest = mcp_auth_key_new()

    assert plain.startswith(f'{MCP_AUTH_KEY_PREFIX}_') and len(plain) > 30
    assert digest == mcp_auth_key_hash(plain) == mcp_auth_key_hash(plain)
    assert plain != digest and len(digest) == 64


def test_lookup_hashed_fetches_by_digest_and_matches_constant_time():
    """The wrapped lookup hashes the incoming key, fetches by hash, and trusts a matching record only."""
    plain, digest = mcp_auth_key_new()
    store = {digest: {'id': 'owner', 'key_hash': digest}}
    looked_up = []

    def fetch_by_hash(h):
        looked_up.append(h)
        return store.get(h)

    lookup = mcp_auth_lookup_hashed(fetch_by_hash)

    assert lookup(plain) == {'id': 'owner', 'key_hash': digest}
    assert lookup('mk_live_forged') is None
    assert looked_up == [digest, mcp_auth_key_hash('mk_live_forged')]
    # A store that answers a prefix query with the wrong row is caught by the compare_digest check.
    sloppy = mcp_auth_lookup_hashed(lambda h: {'id': 'wrong', 'key_hash': 'other'})
    assert sloppy(plain) is None


def test_lookup_hashed_works_with_async_fetch():
    """An async fetch_by_hash stays async through the verifier: awaitable record is confirmed."""
    plain, digest = mcp_auth_key_new()

    async def fetch(h):
        return {'id': 'owner', 'key_hash': digest} if h == digest else None

    verifier = mcp_auth_verifier_new(mcp_auth_lookup_hashed(fetch))

    token = asyncio.run(verifier.verify_token(plain))
    assert token is not None and token.claims['id'] == 'owner'
    assert asyncio.run(verifier.verify_token('mk_live_x')) is None


def test_verifier_known_key_returns_access_token_with_claims():
    """`verify_token` maps the lookup dict into an `AccessToken`: subject, scopes, claims."""
    verifier = mcp_auth_verifier_new(KEYS.get)

    token = asyncio.run(verifier.verify_token('k-1'))

    assert token is not None
    assert token.client_id == 'owner-1' and token.subject == 'owner-1'
    assert token.scopes == ['read', 'write']
    assert token.claims == KEYS['k-1']


def test_verifier_unknown_key_is_none():
    """Unknown, empty and whitespace keys all answer None — the SDK turns that into a 401."""
    verifier = mcp_auth_verifier_new(KEYS.get)

    for key in ('nope', '', '   '):
        assert asyncio.run(verifier.verify_token(key)) is None


def test_caller_is_none_without_auth():
    """A server without a verifier: `mcp_auth_caller` answers None, not an error."""
    assert mcp_auth_caller() is None


def test_stdio_login_reads_the_env_and_binds_the_caller(tmp_path, monkeypatch):
    """The key from `env_name` resolves once at login; inside the same context `mcp_auth_caller` sees it."""
    monkeypatch.setenv('DEMO_MCP_KEY', 'k-2')

    async def scenario():
        return mcp_auth_stdio_login(McpApiKeyVerifier(KEYS.get, env_name='DEMO_MCP_KEY')), mcp_auth_caller()

    bound, inside = asyncio.run(scenario())

    assert bound == {'id': 'guest'} and inside == bound


def test_stdio_login_refuses_missing_or_unknown_key(monkeypatch):
    """No variable, or a key the lookup rejects: login raises before the server serves anything."""
    verifier = McpApiKeyVerifier(KEYS.get, env_name='DEMO_MCP_KEY')
    monkeypatch.delenv('DEMO_MCP_KEY', raising=False)
    with pytest.raises(McpToolError, match='DEMO_MCP_KEY'):
        mcp_auth_stdio_login(verifier)

    monkeypatch.setenv('DEMO_MCP_KEY', 'forged')
    with pytest.raises(McpToolError, match='valid API key'):
        mcp_auth_stdio_login(verifier)


def test_stdio_login_without_env_name_says_so():
    """An HTTP-only verifier (no `env_name`) cannot log in a stdio caller — a clear error, not a KeyError."""
    with pytest.raises(McpToolError, match='env_name'):
        mcp_auth_stdio_login(McpApiKeyVerifier(KEYS.get))


def test_http_wrap_turns_x_api_key_into_bearer():
    """`X-API-KEY: k` reaches the inner app as `Authorization: Bearer k` — the SDK's only channel."""
    seen = _run_wrapped([(b'x-api-key', b'k-1')])

    assert seen == {'x-api-key': 'k-1', 'authorization': 'Bearer k-1'}


def test_http_wrap_normalizes_bare_authorization():
    """A token in `Authorization` without the `Bearer` word gets it — curl sends it that way."""
    seen = _run_wrapped([(b'authorization', b'k-2')])

    assert seen == {'authorization': 'Bearer k-2'}


def test_http_wrap_leaves_anonymous_and_lifespan_alone():
    """No token headers: nothing is added; a lifespan scope passes through without header games."""
    seen = []

    async def inner(scope, receive, send):
        seen.append((scope['type'], {k.decode().lower(): v.decode() for k, v in scope['headers']}))

    wrapped = mcp_auth_http_wrap(inner)

    async def scenario():
        await wrapped({'type': 'http', 'headers': [(b'accept', b'*/*')]}, None, None)
        await wrapped({'type': 'lifespan', 'headers': []}, None, None)

    asyncio.run(scenario())

    assert seen == [('http', {'accept': '*/*'}), ('lifespan', {})]


def test_caller_prefers_the_http_token_over_the_stdio_binding(monkeypatch):
    """When the SDK put an `AccessToken` into the request context, its claims answer — the stdio var does not."""
    class _Tok:
        claims = {'id': 'http-caller'}

    monkeypatch.setattr(mod, 'get_access_token', lambda: _Tok())
    bound = mod._caller.set({'id': 'stdio-caller'})
    try:
        assert mcp_auth_caller() == {'id': 'http-caller'}
    finally:
        mod._caller.reset(bound)

# ── implementation details ──

def _run_wrapped(headers):
    """Push one fake HTTP scope through the wrap and return the headers the inner app saw."""
    seen = {}

    async def inner(scope, receive, send):
        seen.update({k.decode().lower(): v.decode() for k, v in scope['headers']})

    wrapped = mcp_auth_http_wrap(inner)

    async def scenario():
        await wrapped({'type': 'http', 'headers': headers, 'method': 'POST'}, None, None)

    asyncio.run(scenario())
    return seen
