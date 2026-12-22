"""MCP streamable-HTTP client: handshake, tools/list, tools/call in one call.

Search: call an mcp server over http, mcp streamable http client, tools list and tools call without a library
Documentation: mcp_client

A third of agent APIs today expose their endpoints via MCP (JSON-RPC over HTTP
with `Mcp-Session-Id` and SSE responses), and every time the same boilerplate
had to be assembled: initialize → notifications/initialized → tools/call,
parsing of `data:` lines. Plus the main trap of live servers: **MCP does not
have to pass the key through to upstream** — a key-carrying call must fall back
to honest REST when MCP did not relay it.
"""

_MCP_CLIENT_PROTOCOL = '2025-06-18'


def mcp_client_tools(url: str, headers: dict | None = None) -> dict:
    """List the tools of an MCP server: {'tools': [{name, required, properties}]}.

    Search: list the tools of an mcp server, mcp tools and their schemas over http, what can this mcp endpoint do

    Args:
        url: address of the MCP endpoint (usually https://…/mcp).
        headers: request headers (e.g. an API key) — what the server passes on
            upstream is decided by the caller, not here.
    """
    return {'tools': _rpc(url, 'tools/list', {}, headers)}


def mcp_client_call(url: str, tool: str, arguments: dict,
                    headers: dict | None = None) -> dict:
    """Call an MCP tool and return its result (or {'error': …}).

    Search: call an mcp tool by name with arguments, run one tool on an mcp server, mcp tool call result

    ⚠ Some servers do not forward authorization headers upstream: a "Missing
    API key" in the result is not a key error but a fact about the server; in
    that case call the same tool over honest REST.
    """
    r = _rpc(url, 'tools/call', {'name': tool, 'arguments': arguments}, headers)
    return r


# ─── private ───────────────────────────────────────────────────────────────

def _rpc(url: str, method: str, params: dict, headers: dict | None):
    import json
    import urllib.request
    h = {'content-type': 'application/json', 'accept': 'application/json, text/event-stream'}
    h.update(headers or {})
    init = {'jsonrpc': '2.0', 'id': 0, 'method': 'initialize', 'params': {
        'protocolVersion': _MCP_CLIENT_PROTOCOL, 'clientInfo': {'name': 'clacoto', 'version': '1'},
        'capabilities': {}}}
    req = urllib.request.Request(url, data=json.dumps(init).encode(),
                                 headers=h, method='POST')
    with urllib.request.urlopen(req, timeout=20) as resp:
        sid = resp.headers.get('mcp-session-id')
        resp.read()
    hh = dict(h)
    if sid:
        hh['mcp-session-id'] = sid
    body = {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}
    if sid:
        notify = {'jsonrpc': '2.0', 'method': 'notifications/initialized'}
        urllib.request.urlopen(urllib.request.Request(
            url, data=json.dumps(notify).encode(), headers=hh, method='POST'), timeout=20).read()
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=hh, method='POST')
    with urllib.request.urlopen(req, timeout=30) as resp:
        j = json.loads(_body(resp.read().decode()).strip() or '{}')
    if method == 'tools/list':
        return j.get('result', {}).get('tools', [])
    if 'error' in j:
        # A top-level JSON-RPC error is the server refusing, not an empty reply:
        # the caller must tell the two apart.
        return {'error': j['error']}
    res = j.get('result', {})
    if res.get('isError'):
        return {'error': str(res)[:400]}
    txt = ''.join(c.get('text', '') for c in res.get('content', []) if isinstance(c, dict))
    try:
        return json.loads(txt)
    except (ValueError, TypeError):
        return {'text': txt}


def _body(raw: str) -> str:
    out = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith('data:')]
    return '\n'.join(out) if out else raw
