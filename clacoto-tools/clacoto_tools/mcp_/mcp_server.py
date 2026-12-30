"""One entry point to a configured MCP server: create it, mount it into FastAPI, or serve stdio.

Search: create mcp server with defaults, mount mcp server into fastapi app, run mcp server over stdio, mcp host allow-list 421
Documentation: mcp_kit

`mcp_server_new` wraps the SDK's `MCPServer` with the settings that were learned the hard
way on real installations:

- the SDK enables DNS-rebinding protection for its own `host=127.0.0.1` default, so a
  request with a real `Host:` header answers **421** the moment you mount the app into
  another server — `hosts=` builds the allow-list, and mounting without one explicitly
  turns the protection off (the host app then owns edge security);
- a `token_verifier=` only takes effect together with `auth=AuthSettings(...)` — with the
  verifier alone every request 401s, valid key or not; `mcp_server_new` pairs them,
- mounting runs `session_manager.run()` inside the **host** lifespan, because a mounted
  sub-application's own lifespan never executes — without this every request hangs or
  fails with "task group is not started".

stdio is the second transport: `mcp_server_stdio` serves the same server on
stdin/stdout, protocol on stdout only — anything logged to stdout would corrupt the
channel, so the log streams are moved to stderr first.
"""
from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from weakref import WeakKeyDictionary

import anyio
from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings
from mcp.server.streamable_http import TransportSecuritySettings

from clacoto_tools.mcp_.mcp_auth import McpApiKeyVerifier, mcp_auth_http_wrap, mcp_auth_stdio_login

# What `mcp_server_new` remembered for `mcp_server_mount` and `mcp_server_stdio`, keyed by
# the server object; nothing is hung on the SDK instance itself.
MCP_SERVER_OPTIONS: WeakKeyDictionary = WeakKeyDictionary()


def mcp_server_new(name: str, version: str, instructions: str | None = None,
                   hosts: list[str] | None = None, verifier=None,
                   scopes: list[str] | None = None, guards: list | None = None,
                   oauth_provider=None, issuer_url: str | None = None,
                   resource_url: str | None = None, **kwargs) -> MCPServer:
    """A configured `MCPServer`: identity, instructions, host allow-list, API-key verifier.

    Search: create an mcp server, mcp server with api key auth, mcp server with allowed hosts, server instructions for the agent

    Args:
        name: server id shown to the client (`serverInfo.name`).
        version: server version (`serverInfo.version`).
        instructions: text the client hands to its model about how to use this server.
        hosts: hostnames this server is reached by (`Host:` allow-list for the HTTP
            transport); None — the protection stays off, the mounting app owns it, but a
            server **with a verifier** must name them (see ⚠).
        verifier: an `mcp_auth_verifier_new` object (or any SDK `TokenVerifier`); None —
            the HTTP endpoint is anonymous.
        oauth_provider: an `oauth_provider_new` result — the server also runs the
            authorization server (`/authorize`, `/token`, `/register`, `/revoke`)
            and the SDK verifies tokens through the provider. Mutually exclusive
            with `verifier`.
        issuer_url / resource_url: canonical issuer and resource-server URLs for
            `AuthSettings`; default to `https://<first host>/` and the issuer.
            Pass the real `https://host/mcp` resource URL for OAuth (Step C).
        scopes: scopes every token must carry (`AuthSettings.required_scopes`); with
            `oauth_provider` they are also the registration scopes.
        guards: callables `guard(name, fn) -> fn` that `mcp_tool_add` wraps around every
            registered tool, listed in the order a call flows through them — e.g.
            `[mcp_audit_guard(), mcp_limit_guard(...), function_idem_guard(...)]`.
        **kwargs: passed to `MCPServer` untouched (lifespan, debug, cache_hints…).

    Returns:
        MCPServer: register tools with `mcp_tool_add`, publish with `mcp_server_mount` or
        `mcp_server_stdio`.

    ⚠ A verifier without hosts is refused at construction: mounted such a server either
    421s every real hostname (the SDK default allow-list) or opens the endpoint to DNS
    rebinding — both are configuration bugs, so naming the hosts is forced. An anonymous
    local/dev server may omit them.
    """
    if verifier is not None and oauth_provider is not None:
        raise ValueError('mcp_server_new: pass either a verifier or an oauth_provider, not both')
    if verifier is not None and not hosts:
        raise ValueError('mcp_server_new: a server with a verifier must name its hosts — '
                         "e.g. hosts=['mcp.example.test'] for what the mount will serve; "
                         'drop the verifier for an anonymous local server.')
    if oauth_provider is not None and not hosts and not issuer_url:
        raise ValueError('mcp_server_new: a server with an oauth_provider needs hosts or '
                         'an explicit issuer_url.')
    security = None
    if hosts:
        # A `host:*` entry matches only with an explicit port (see `_is_allowed` in the
        # SDK), and a plain `Host:` header usually has none — list both shapes.
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[h for host in hosts for h in (host, f'{host}:*')],
            allowed_origins=[f'{scheme}{host}' for host in hosts for scheme in ('http://', 'https://')]
                            + [f'{scheme}{host}:*' for host in hosts for scheme in ('http://', 'https://')],
        )
    auth = None
    if oauth_provider is not None:
        from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
        issuer = _issuer_canonical(issuer_url or f'https://{hosts[0]}')
        if resource_url and not getattr(oauth_provider, 'resource_urls', ()):
            # One resource on this server: bind /authorize to it by default.
            oauth_provider.resource_urls = (str(resource_url).rstrip('/'),)
        auth = AuthSettings(
            issuer_url=issuer,
            resource_server_url=resource_url or issuer,
            required_scopes=scopes or [],
            scopes_supported=scopes or None,
            validate_token_resource=True,
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=scopes or None, default_scopes=scopes or None),
            revocation_options=RevocationOptions(enabled=True))
    elif verifier is not None:
        issuer = _issuer_canonical(issuer_url or f'https://{hosts[0]}')
        auth = AuthSettings(issuer_url=issuer, resource_server_url=resource_url or issuer,
                            required_scopes=scopes or [], # An API key carries no RFC 8707 resource: checking it would refuse every key.
                            validate_token_resource=bool(resource_url)
                            and not isinstance(verifier, McpApiKeyVerifier))
    server = MCPServer(name=name, version=version, instructions=instructions,
                       token_verifier=verifier, auth_server_provider=oauth_provider,
                       auth=auth, **kwargs)
    MCP_SERVER_OPTIONS[server] = {'hosts': hosts, 'verifier': verifier,
                                  'oauth_provider': oauth_provider, 'security': security,
                                  'guards': list(guards or [])}
    return server


def mcp_server_mount(app, server: MCPServer, path: str = '/mcp'):
    """Serve `server` over Streamable HTTP inside an existing FastAPI/Starlette app.

    Search: mount mcp server into fastapi, mcp endpoint /mcp on existing app, mcp lifespan session manager

    The MCP endpoint lands at `path` (default `/mcp`); the host app keeps its own routes.
    Returns the host app, for chaining.

    ⚠ Mount before the app starts: the lifespan wrapper below replaces
    `app.router.lifespan_context`, and a started application reads it no more.

    ⚠ The `Host:` allow-list travels with the server object from `mcp_server_new(hosts=…)`;
    without it the SDK's localhost default would answer 421 to every real hostname, while
    passing no protection at all leaves the endpoint open to rebinding — a hosted server
    must name its hosts.
    """
    options = MCP_SERVER_OPTIONS.get(server, {})
    security = options.get('security')
    if security is None:
        security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    sub = server.streamable_http_app(streamable_http_path=path, transport_security=security)
    if options.get('verifier') is not None:
        # X-API-KEY and a bare Authorization must reach the SDK's bearer backend — see mcp_auth.
        sub = mcp_auth_http_wrap(sub)
    app.mount('', sub)

    session_manager = server.session_manager
    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def _lifespan(inner_app):
        # A mounted app's own lifespan never runs, and the session manager's task group
        # must be open for the whole time the host serves.
        async with original_lifespan(inner_app), session_manager.run():
            yield

    app.router.lifespan_context = _lifespan
    return app


def mcp_server_stdio(server: MCPServer):
    """Run `server` over stdio, blocking: protocol on stdout, logs on stderr.

    Search: run mcp server on stdio, mcp server subprocess transport, mcp stdio logs to stderr

    When the server was built with a verifier that names an environment variable
    (`mcp_auth_verifier_new(env_name=…)`), the key is checked **before** the first message:
    a launcher with no key hears one clear error instead of a broken handshake.

    ⚠ Anything printed to stdout except protocol frames corrupts the channel — this
    function moves the log streams there, but a bare `print()` in a tool would still land
    on stdout; tools must log, not print.
    """
    verifier = MCP_SERVER_OPTIONS.get(server, {}).get('verifier')
    if verifier is not None and getattr(verifier, 'env_name', None):
        mcp_auth_stdio_login(verifier)
    _logs_to_stderr()

    async def _serve():
        await server.run_stdio_async()

    anyio.run(_serve)


# ── implementation details ──

def _logs_to_stderr() -> None:
    """Point every stdout stream handler at stderr; with no handlers at all, add a stderr one.

    `logging_init` writes its flat copy to stdout — right for a container, fatal for the
    stdio transport. `logging.StreamHandler.setStream` exists precisely for this redirect.
    """
    root = logging.getLogger()
    seen = False
    for handler in root.handlers:
        if isinstance(handler, logging.StreamHandler) and getattr(handler, 'stream', None) is sys.stdout:
            handler.setStream(sys.stderr)
            seen = True
    if not root.handlers:
        root.addHandler(logging.StreamHandler(sys.stderr))


def _issuer_canonical(issuer_url: str) -> str:
    """The issuer as `oauth_provider` publishes it: a root gains a slash, a path stays as given."""
    from pydantic import AnyHttpUrl
    return str(AnyHttpUrl(str(issuer_url).rstrip('/')))
