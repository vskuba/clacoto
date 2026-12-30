"""A runnable two-tool MCP demo server: the template to point any client at.

Search: run mcp demo server, mcp example server stdio http, two tool demo for client testing
Documentation: mcp_kit

Two synthetic notes tools — one read-only, one destructive — exactly what the acceptance
e2e drives, kept in one file so a product can copy it or a person can run it now::

    python -m clacoto_tools.mcp_.mcp_demo --http 8790     # or --stdio (default)

With `DEMO_MCP_KEY` set in the environment the server demands that API key (stdio: from
the variable itself; HTTP: `X-API-KEY: <key>` or `Authorization: Bearer <key>`). Without
it the demo runs anonymous — a client harness without a key ceremony.
"""
from __future__ import annotations

import os
from typing import Any

from clacoto_tools.mcp_.mcp_auth import mcp_auth_caller, mcp_auth_verifier_new
from clacoto_tools.mcp_.mcp_error import McpToolError
from clacoto_tools.mcp_.mcp_server import mcp_server_mount, mcp_server_new, mcp_server_stdio
from clacoto_tools.mcp_.mcp_tool import mcp_tool_add

# Synthetic store; a real product keeps this outside the tool module.
MCP_DEMO_NOTES = {'n-1': 'buy milk', 'n-2': 'call the bank'}
MCP_DEMO_ENV_KEY = 'DEMO_MCP_KEY'


def mcp_demo_server_new(hosts: list[str] | None = None, key: str | None = None):
    """The demo `MCPServer`: two tools, and auth only when a key was given or set in the env.

    Search: build mcp demo server object, mcp demo with api key from env

    Args:
        hosts: hosts the HTTP mount will serve; required with a key (`mcp_server_new`
            refuses a verifier without hosts) — pass ['127.0.0.1'] for local.
        key: the accepted API key; None falls back to the DEMO_MCP_KEY variable — set it
            explicitly in tests that must refuse a caller who sent no key at all.
    """
    accepted = key if key is not None else (os.environ.get(MCP_DEMO_ENV_KEY) or '').strip()
    server = mcp_server_new('mcp-demo', '0.1',
                            instructions='Synthetic notes. Call demo_note_list before deleting.',
                            hosts=hosts or None,
                            verifier=mcp_auth_verifier_new(
                                lambda k: {'id': 'demo'} if accepted and k == accepted else None,
                                env_name=MCP_DEMO_ENV_KEY)
                            if accepted else None)
    _demo_tools(server)
    return server


def _demo_tools(server) -> None:
    """The two demo tools, shared by the key and OAuth builds."""

    def demo_note_list() -> dict[str, Any]:
        """List the ids and bodies of the demo notes. Read-only; nothing changes."""
        return {'notes': MCP_DEMO_NOTES, 'caller': (mcp_auth_caller() or {}).get('id')}

    def demo_note_delete(note_id: str) -> dict[str, Any]:
        """Delete one demo note for good. Unknown ids answer an actionable error."""
        if note_id not in MCP_DEMO_NOTES:
            raise McpToolError(f"No note '{note_id}'. Call demo_note_list to see what exists.")
        return {'deleted': MCP_DEMO_NOTES.pop(note_id)}

    mcp_tool_add(server, demo_note_list, title='List demo notes', read_only=True)
    mcp_tool_add(server, demo_note_delete, title='Delete a demo note',
                 read_only=False, destructive=True)


def mcp_demo_oauth_app_new(port: int, host: str = '127.0.0.1'):
    """A FastAPI app with the demo over OAuth 2.1 (in-memory store, test login).

    Search: mcp demo oauth server, demo authorization server loopback

    The login is a clearly marked test one — every consent visit is the demo user —
    so it only makes sense on loopback: a non-loopback host is refused, never
    silently auto-logged-in. Issuer is `http://127.0.0.1:<port>`; the printed
    `claude mcp add` command is the one that works for such a local server.
    """
    if host not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError(f'--oauth demo login is loopback-only; bind {host!r} refused')
    from clacoto_tools.oauth_.oauth_provider import oauth_provider_new
    from clacoto_tools.oauth_.oauth_routes import oauth_routes_new
    from clacoto_tools.oauth_.oauth_store import oauth_store_new_memory
    issuer = f'http://127.0.0.1:{port}'
    provider = oauth_provider_new(
        issuer, oauth_store_new_memory(),
        login_user=lambda request: {'id': 'demo-user-1', 'email': 'demo@example.test'},
        allowed_scopes=['read'], resource_urls=[f'{issuer}/mcp'])
    server = mcp_server_new('mcp-demo', '0.1',
                            instructions='Synthetic notes. Call demo_note_list before deleting.',
                            hosts=['127.0.0.1'], oauth_provider=provider,
                            issuer_url=issuer, resource_url=f'{issuer}/mcp', scopes=['read'])
    _demo_tools(server)
    from fastapi import FastAPI
    app = FastAPI()
    app.routes.extend(oauth_routes_new(provider, valid_scopes=['read']))
    mcp_server_mount(app, server)
    return app


def mcp_demo_http_run(port: int = 8791, hosts: list[str] | None = None,
                      oauth: bool = False) -> None:
    """Serve the demo over Streamable HTTP on 127.0.0.1:port, blocking (uvicorn).

    Search: run mcp demo on http port, uvicorn mcp server demo
    """
    import uvicorn
    if oauth:
        host = (hosts or ['127.0.0.1'])[0]
        app = mcp_demo_oauth_app_new(port, host=host)
        print('mcp-demo --oauth: DEMO test login (every consent visit is demo-user-1), '
              'in-memory store, loopback only.', flush=True)
        print(f'Add to Claude Code:  claude mcp add --transport http mcp-demo '
              f'http://127.0.0.1:{port}/mcp', flush=True)
    else:
        from fastapi import FastAPI
        app = FastAPI()
        mcp_server_mount(app, mcp_demo_server_new(hosts=hosts or ['127.0.0.1']))
        host = '127.0.0.1'
    uvicorn.run(app, host=host, port=port, log_level='warning')


def mcp_demo_stdio_run() -> None:
    """Serve the demo over stdio, blocking — what an MCP client launcher spawns.

    Search: run mcp demo over stdio, mcp server subprocess entry
    """
    mcp_server_stdio(mcp_demo_server_new(hosts=['127.0.0.1']))


# ── implementation details ──

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(prog='mcp_demo')
    parser.add_argument('--http', type=int, metavar='PORT',
                        help='serve over Streamable HTTP at 127.0.0.1:<PORT>')
    parser.add_argument('--stdio', action='store_true', help='serve over stdin/stdout (default)')
    parser.add_argument('--hosts', default='', help='comma-separated hostnames for the Host allow-list')
    parser.add_argument('--oauth', action='store_true',
                        help='OAuth 2.1 demo (loopback only, in-memory store, test login)')
    args = parser.parse_args()
    if args.http:
        mcp_demo_http_run(args.http, [h.strip() for h in args.hosts.split(',') if h.strip()] or None,
                          oauth=args.oauth)
    else:
        mcp_demo_stdio_run()
