"""API-key access for an MCP server on both transports, with one question back: `who is calling`.

Search: api key for mcp server, bearer and x-api-key token for tools, who calls this tool, pluggable token verifier
Documentation: mcp_kit

HTTP: `mcp_auth_verifier_new(lookup)` builds a verifier for the SDK's auth middleware —
the SDK's `BearerAuthBackend` calls `verify_token` with the bearer token it pulled from
`Authorization`; ours runs the caller's `lookup(key) -> dict | None` and returns an
`AccessToken` carrying that dict as `claims`. `X-API-KEY` reaches the same verifier through
`mcp_auth_http_wrap(app)`, which copies the header into `Authorization: Bearer …` — the
parsing itself is `auth_primitive.auth_token_of`, so the accepted headers and the optional
`Bearer` prefix are one set with every other service in the layer.

stdio: the key cannot come from a header; it comes from the environment. The verifier is
built with `env_name=...`, and `mcp_server_stdio` calls `mcp_auth_stdio_login` before the
first message — a missing or unknown key stops the server there, not in each tool.

Inside a tool, `mcp_auth_caller()` answers both transports alike: the dict the `lookup`
returned, or `None` when the server runs without auth.

For stores that keep only key hashes: `mcp_auth_key_new()` mints a (plaintext, hash) pair,
`mcp_auth_key_hash` hashes one, and `mcp_auth_lookup_hashed(fetch_by_hash)` turns a fetch by
hash into the `lookup` this module expects — so a database never sees the plaintext key.

OAuth is step C: `mcp_auth_oauth_verifier_new(provider, resource_url)` is a different
object satisfying the same SDK `TokenVerifier` protocol — hash lookup, expiry, revocation
and audience (`resource`) live in the provider, so `mcp_auth_caller()` does not change.
`mcp_server_new(oauth_provider=…)` instead lets the SDK use the provider directly as the
verifier (`ProviderTokenVerifier`) with `validate_token_resource=True`; 401 vs 403 is then
the SDK's `RequireAuthMiddleware` job (unknown / wrong-resource token — 401; valid token
missing a required scope — 403).
"""
from __future__ import annotations

import contextvars
import hashlib
import hmac
import inspect
import os
from functools import partial

import anyio
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from starlette.requests import HTTPConnection

from clacoto_tools.auth_.auth_primitive import auth_token_new, auth_token_of
from clacoto_tools.mcp_.mcp_error import McpToolError

# The caller resolved at stdio login; empty over HTTP, where the SDK's own context is read.
_caller: contextvars.ContextVar[dict | None] = contextvars.ContextVar('mcp_auth_caller', default=None)

# Prefix of a freshly minted key: greppable in logs and configs, tells a human it is live.
MCP_AUTH_KEY_PREFIX = 'mk_live'


class McpApiKeyVerifier:
    """A `lookup(key) -> dict | None` presented as the SDK's `TokenVerifier`.

    The SDK asks `verify_token` for every HTTP request; stdio asks the same object once,
    from the environment (`env_name`). `subject` becomes the caller id, `scopes` the list
    the caller's dict may carry under `'scopes'`, and the whole dict travels in `claims`
    so `mcp_auth_caller()` can hand it back inside a tool.

    `lookup` may be a plain function or a coroutine function; a plain one runs in a worker
    thread during HTTP serving, so a synchronous database call never blocks the event loop.
    """

    def __init__(self, lookup, *, env_name: str | None = None):
        self._lookup = lookup
        self.env_name = env_name

    async def verify_token(self, token: str) -> AccessToken | None:
        """Key to `AccessToken`, unknown key — None (the SDK answers 401)."""
        caller = await self.acaller(token)
        if caller is None:
            return None
        subject = str(caller.get('id') or caller.get('name') or caller.get('subject') or '')
        return AccessToken(
            token=token,
            client_id=subject or 'api-key',
            scopes=list(caller.get('scopes') or []),
            subject=subject or None,
            claims=caller,
        )

    async def acaller(self, key: str) -> dict | None:
        """The caller dict for a raw key, awaited: sync lookups run in a thread."""
        key = (key or '').strip()
        if not key:
            return None
        if inspect.iscoroutinefunction(self._lookup):
            return await self._lookup(key)
        result = await anyio.to_thread.run_sync(partial(self._lookup, key))
        if inspect.isawaitable(result):
            result = await result
        return result

    def caller(self, key: str) -> dict | None:
        """The caller dict for a raw key, empty and unknown keys — None.

        Search: resolve api key to caller dict, check mcp key against lookup

        For a synchronous `lookup`; an async one is awaited here only while no event loop
        is running (the stdio pre-flight) — inside a loop, await `acaller` instead.
        """
        key = (key or '').strip()
        if not key:
            return None
        result = self._lookup(key)
        if not inspect.isawaitable(result):
            return result
        import asyncio
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(result)
        result.close()
        raise McpToolError('This key lookup is async; inside a running loop await verifier.acaller(key) '
                           'instead of the sync caller().')


def mcp_auth_verifier_new(lookup, *, env_name: str | None = None) -> McpApiKeyVerifier:
    """A token verifier for `mcp_server_new(verifier=...)` from a `lookup(key) -> dict | None`.

    Search: build api key verifier for mcp server, turn key lookup into mcp auth, token verifier from function

    Args:
        lookup: `key -> caller dict | None`; hashing and storage are the caller's business
            (what fits — bcrypt via `auth_password_hash`, or a direct column lookup).
        env_name: for stdio, the environment variable holding the key; unused over HTTP.

    Returns:
        McpApiKeyVerifier: satisfies the SDK's `TokenVerifier` protocol. `lookup` may be
        sync or async; a sync one runs in a thread when serving HTTP.
    """
    return McpApiKeyVerifier(lookup, env_name=env_name)


class McpOAuthVerifier:
    """An OAuth provider's tokens as the SDK's `TokenVerifier`, bound to one resource URL.

    Search: oauth token verifier resource audience, verify oauth access token for mcp server

    `verify_token` delegates to `provider.load_access_token` (hash lookup, expiry,
    revocation, scopes, `claims` = the user dict from login) and then refuses tokens
    issued for another resource — and tokens with no `resource` at all: both answer
    None, which the SDK turns into a 401. A token missing a
    required scope still answers, with its scopes — `RequireAuthMiddleware` turns
    that into a 403, as the spec says.
    """

    def __init__(self, provider, resource_url: str, required_scopes=()):
        if not resource_url:
            raise ValueError('mcp_auth_oauth_verifier_new: resource_url is required')
        self.provider = provider
        self.resource_url = str(resource_url).rstrip('/')
        self.required_scopes = tuple(required_scopes)

    async def verify_token(self, token: str) -> AccessToken | None:
        """Token to `AccessToken`, unknown / expired / revoked / other-resource — None."""
        access = await self.provider.load_access_token(token)
        if access is None:
            return None
        if not access.resource or not _resource_matches(access.resource, self.resource_url):
            return None  # unbound tokens are refused: audience must be this server
        return access


def _resource_matches(token_resource: str, resource_url: str) -> bool:
    """Canonical URL comparison: trailing slash and default port do not matter."""
    from pydantic import AnyHttpUrl, ValidationError
    try:
        return str(AnyHttpUrl(token_resource)).removesuffix('/') == str(
            AnyHttpUrl(resource_url)).removesuffix('/')
    except ValidationError:
        return False


def mcp_auth_oauth_verifier_new(provider, resource_url: str, required_scopes=()) -> McpOAuthVerifier:
    """A token verifier for `mcp_server_new(verifier=…)` over an `oauth_provider_new` result.

    Search: build oauth verifier for mcp server, token verifier from oauth provider

    Args:
        provider: the authorization-server provider (or any object with
            `async load_access_token(token) -> AccessToken | None`).
        resource_url: this server's canonical URL, e.g. `https://mcp.example.test/mcp`.
        required_scopes: recorded for the caller; the SDK's middleware enforces
            them as 403s when `mcp_server_new(scopes=…)` is used.
    """
    return McpOAuthVerifier(provider, resource_url, required_scopes)


def mcp_auth_key_new(prefix: str = MCP_AUTH_KEY_PREFIX) -> tuple[str, str]:
    """Mint one API key: (plaintext shown once, stored hash).

    Search: generate api key with prefix, mint mcp api key, key hash for storing

    The plaintext is `mk_live_<43-char secret>` — 32 bytes of randomness from
    `auth_token_new`, so nobody invents a second generator here. The hash is what a
    product stores; the plaintext never lands in a database.
    """
    plain = f'{prefix}_{auth_token_new()}'
    return plain, mcp_auth_key_hash(plain)


def mcp_auth_key_hash(plain: str) -> str:
    """SHA-256 hex of a key — the right hash for a high-entropy API key.

    Search: hash api key for storing, sha256 vs bcrypt for api key

    bcrypt (what `auth_password_hash` uses) is built for *passwords*: human guesses with a
    few bits of entropy, so the hash must be slow to make offline brute force expensive.
    An API key here is 256 random bits — nothing to brute force, slow or fast — while
    `verify_token` runs on every request, and a bcrypt cost parameter would add ~100 ms of
    latency per call and lock the table to that cost forever. SHA-256 of a key nobody can
    guess is the honest choice; the key also carries a `key:`-friendly prefix.
    """
    return hashlib.sha256(plain.encode('utf-8')).hexdigest()


def mcp_auth_lookup_hashed(fetch_by_hash):
    """A `lookup` for `mcp_auth_verifier_new` over a store keyed by the key hash.

    Search: lookup api key by hash, verify hashed api key against store, constant time api key compare

    Args:
        fetch_by_hash: `hash -> dict | None`, sync or async — a SELECT by the hash column.
            If the returned dict carries its own `'key_hash'` (a store that answers by
            prefix, not exact), the pair is compared with `hmac.compare_digest` before it
            is trusted — a constant-time match, so a prefix lookup cannot leak which
            stored hash began alike.

    Returns:
        callable: the `lookup(key)` the verifier expects.
    """
    def lookup(key: str):
        digest = mcp_auth_key_hash((key or '').strip())
        found = fetch_by_hash(digest)
        if inspect.isawaitable(found):
            # An async store: hand the verifier a coroutine that confirms after the fetch;
            # `acaller` awaits it, sync `caller` runs it while no loop is busy.
            async def _awaited():
                return _confirm(await found, digest)
            return _awaited()
        return _confirm(found, digest)
    return lookup


def mcp_auth_stdio_login(verifier: McpApiKeyVerifier) -> dict:
    """Bind the stdio caller from the environment; call before the server serves its first message.

    Search: authenticate mcp stdio server from env key, read mcp api key from environment

    Returns:
        dict: the caller — the same object `mcp_auth_caller()` will answer with.

    ⚠ Raises `McpToolError` when the variable is unset or the key is unknown: on stdio a
    late refusal would look like a broken tool, while a start-time one is a clear crash of
    the launcher.
    """
    if verifier.env_name is None:
        raise McpToolError('The stdio key needs an env_name given to mcp_auth_verifier_new.')
    key = os.environ.get(verifier.env_name, '')
    caller = verifier.caller(key)
    if caller is None:
        raise McpToolError(f'Set {verifier.env_name} to a valid API key to use this server over stdio.')
    _caller.set(caller)
    return caller


def mcp_auth_caller() -> dict | None:
    """Who is calling this tool — the caller's dict from the key `lookup`, or None.

    Search: who is calling this mcp tool, current api key caller inside tool, identity of the mcp request

    HTTP reads the SDK's per-request access token (`get_access_token`, set by the auth
    middleware we wire in `mcp_server_new`); stdio reads what `mcp_auth_stdio_login` bound.
    A tool must treat `None` as "unauthenticated server", not as an error — a server built
    without a verifier is legitimately anonymous.
    """
    token = get_access_token()
    if token is not None and isinstance(token.claims, dict):
        return token.claims
    return _caller.get()


def mcp_auth_http_wrap(app):
    """ASGI wrapper: `X-API-KEY` (or a bare `Authorization`) becomes a standard `Bearer`.

    Search: x-api-key header for mcp http server, accept api key header in mcp, normalize auth header before sdk

    The SDK's bearer backend understands only `Authorization: Bearer <token>`; the layer's
    clients send keys the `auth_primitive` way too. This copies the token — parsing is
    delegated to `auth_token_of`, so both trees accept the same headers — and hands the
    request on. No token at all: the request goes through unchanged and the SDK answers 401.
    """
    async def _wrapped(scope, receive, send):
        if scope['type'] in ('http', 'websocket'):
            token = auth_token_of(HTTPConnection(scope, receive))
            if token:
                scope = dict(scope)
                scope['headers'] = [(k, v) for k, v in scope.get('headers', [])
                                    if k.lower() != b'authorization']
                scope['headers'].append((b'authorization', f'Bearer {token}'.encode('latin-1')))
        await app(scope, receive, send)
    return _wrapped


# ── implementation details ──

def _confirm(record, digest: str) -> dict | None:
    """Trust a fetched record only if its stored hash matches, constant-time; None — None."""
    if record is None:
        return None
    stored = record.get('key_hash') if isinstance(record, dict) else None
    if stored is not None and not hmac.compare_digest(str(stored), digest):
        return None
    return record
