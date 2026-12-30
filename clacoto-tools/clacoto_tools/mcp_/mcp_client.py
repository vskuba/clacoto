"""MCP streamable-HTTP client: handshake, tools/list, tools/call in one call.

Search: call an mcp server over http, mcp streamable http client, tools list and tools call without a library
Documentation: mcp_client

A third of agent APIs today expose their endpoints via MCP (JSON-RPC over HTTP
with `Mcp-Session-Id` and SSE responses), and every time the same boilerplate
had to be assembled: initialize → notifications/initialized → tools/call,
parsing of `data:` lines. Plus the main trap of live servers: **MCP does not
have to pass the key through to upstream** — a key-carrying call must fall back
to honest REST when MCP did not relay it.

The client speaks by hand over `urllib`, no SDK dependency. It first probes
`server/discover` at the stateless 2026-07-28 revision; a server that answers
with `supportedVersions` naming 2026-07-28 is used statelessly — every request
carries the version in the `MCP-Protocol-Version` header and in a `_meta`
envelope, no `initialize`, no session id, no `notifications/initialized`. Any
other answer falls back to the `initialize` handshake at 2025-06-18 and then
adopts whatever `protocolVersion` the server answers with, sending that back
in the header on every later request. `tools/list` follows `nextCursor`
pagination; `tools/call` unfolds `structuredContent` when the server sent one.
"""

from __future__ import annotations

# The offered handshake revision; the server's counter-offer wins afterwards.
_MCP_CLIENT_PROTOCOL = '2025-06-18'
# The stateless revision probed with `server/discover` before the handshake.
_MCP_CLIENT_MODERN_PROTOCOL = '2026-07-28'
# Reserved `_meta` keys of the 2026-07-28 per-request envelope.
_MCP_CLIENT_META_VERSION = 'io.modelcontextprotocol/protocolVersion'
_MCP_CLIENT_META_CLIENT_INFO = 'io.modelcontextprotocol/clientInfo'
_MCP_CLIENT_META_CAPABILITIES = 'io.modelcontextprotocol/clientCapabilities'
# Handshake timeout (initialize / server/discover) and method timeout when the
# caller passes no `timeout`; a caller timeout overrides both.
MCP_CLIENT_HANDSHAKE_TIMEOUT = 20
MCP_CLIENT_METHOD_TIMEOUT = 30
# Default ceiling on one HTTP response body; a bigger body is an error, not a
# guess at a truncated JSON document.
MCP_CLIENT_MAX_BYTES = 1_000_000


def mcp_client_tools(url: str, headers: dict | None = None, *,
                     timeout: float | None = None, max_bytes: int | None = None) -> dict:
    """List the tools of an MCP server: {'tools': [{name, required, properties}]}.

    Search: list the tools of an mcp server, mcp tools and their schemas over http, what can this mcp endpoint do

    Args:
        url: address of the MCP endpoint (usually https://…/mcp).
        headers: request headers (e.g. an API key) — what the server passes on
            upstream is decided by the caller, not here.
        timeout: seconds for every request; None keeps the defaults — 20 for the
            handshake, 30 for the method call.
        max_bytes: ceiling on one response body; None keeps
            `MCP_CLIENT_MAX_BYTES`.

    Returns:
        `{'tools': [...]}` with every page of `tools/list` merged. A JSON-RPC
        error on the first page gives `{'tools': []}` as before; an HTTP 401
        gives `{'tools': [], 'error': …}` naming the `resource_metadata` URL
        when the server sent one.
    """
    session = _connect(url, headers, timeout=timeout, max_bytes=max_bytes)
    if session['error']:
        return {'tools': [], 'error': session['error']}
    tools: list = []
    cursor = None
    seen_cursors = set()
    for _ in range(100):  # a page loop must end even on a server that cycles cursors
        params: dict = {} if cursor is None else {'cursor': cursor}
        try:
            parsed = _request(session, url, 'tools/list', params,
                              timeout=_method_timeout(timeout), max_bytes=max_bytes)
        except (_TooLarge, _HttpStatus) as exc:
            return {'tools': tools, 'error': str(exc)}
        if 'error' in parsed:
            break  # first page: empty list; later page: what was already gathered
        result = parsed.get('result') or {}
        if not isinstance(result, dict):
            break
        if result.get('resultType') == 'input_required':
            return {'tools': [], 'error': _input_required_message(result)}
        tools.extend(result.get('tools') or [])
        nxt = result.get('nextCursor')
        if not isinstance(nxt, str) or not nxt or nxt in seen_cursors:
            break
        seen_cursors.add(nxt)
        cursor = nxt
    return {'tools': tools}


def mcp_client_call(url: str, tool: str, arguments: dict,
                    headers: dict | None = None, *,
                    timeout: float | None = None, max_bytes: int | None = None) -> dict:
    """Call an MCP tool and return its result (or {'error': …}).

    Search: call an mcp tool by name with arguments, run one tool on an mcp server, mcp tool call result

    Args:
        url: address of the MCP endpoint (usually https://…/mcp).
        tool: the tool name to call.
        arguments: the tool arguments, passed through untouched.
        headers: request headers (e.g. an API key).
        timeout: seconds for every request; None keeps the defaults — 20 for the
            handshake, 30 for the method call.
        max_bytes: ceiling on one response body; None keeps
            `MCP_CLIENT_MAX_BYTES`.

    Returns:
        The `structuredContent` dict when the server sent one; otherwise the
        parsed JSON of the text content, `{'text': …}` when that is not JSON,
        and `{'error': …}` for a JSON-RPC error, an `isError` result or an
        HTTP status (a 401 names its `resource_metadata` when present).

    ⚠ Some servers do not forward authorization headers upstream: a "Missing
    API key" in the result is not a key error but a fact about the server; in
    that case call the same tool over honest REST.
    """
    session = _connect(url, headers, timeout=timeout, max_bytes=max_bytes)
    if session['error']:
        return {'error': session['error']}
    try:
        parsed = _request(session, url, 'tools/call',
                          {'name': tool, 'arguments': arguments},
                          timeout=_method_timeout(timeout), max_bytes=max_bytes)
    except (_TooLarge, _HttpStatus) as exc:
        return {'error': str(exc)}
    if 'error' in parsed:
        # A top-level JSON-RPC error is the server refusing, not an empty reply:
        # the caller must tell the two apart.
        return {'error': parsed['error']}
    res = parsed.get('result') or {}
    if not isinstance(res, dict):
        return {'error': str(res)[:400]}
    if res.get('resultType') == 'input_required':
        return {'error': _input_required_message(res)}
    if res.get('isError'):
        return {'error': str(res)[:400]}
    structured = res.get('structuredContent')
    if isinstance(structured, dict):
        return structured
    txt = ''.join(c.get('text', '') for c in res.get('content', []) if isinstance(c, dict))
    try:
        return json.loads(txt)
    except (ValueError, TypeError):
        return {'text': txt}


# ─── private ───────────────────────────────────────────────────────────────

import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request


def _open(req, timeout=None):
    """Open a request on a private no-redirect opener — the one seam for tests.

    A redirect is an answer, not a hop: the private opener hands the 3xx back
    instead of copying the caller's Authorization to another origin, and the
    process-wide `urllib.request._opener` is left untouched.
    """
    from clacoto_tools.http_.http_no_redirect import http_no_redirect_opener
    return http_no_redirect_opener().open(req, timeout=timeout)


class _TooLarge(Exception):
    """One response body passed the `max_bytes` ceiling."""


class _HttpStatus(Exception):
    """An HTTP status other than 200, with the 401 message already readable."""


def _connect(url: str, headers: dict | None, *, timeout: float | None,
             max_bytes: int | None) -> dict:
    """Negotiate with the server: discover 2026-07-28 first, else initialize.

    Returns a session dict: `version` (adopted), `session_id` (None when the
    server is stateless or gave none), `stateless` and the `headers` to reuse.
    A failed handshake carries its readable message in `error` and no request
    follows it.
    """
    base = {'content-type': 'application/json',
            'accept': 'application/json, text/event-stream'}
    base.update(headers or {})
    session = {'version': _MCP_CLIENT_PROTOCOL, 'session_id': None,
               'stateless': False, 'error': None, 'headers': base}
    handshake_timeout = timeout if timeout is not None else MCP_CLIENT_HANDSHAKE_TIMEOUT
    if _try_discover(session, url, handshake_timeout, max_bytes):
        session['headers']['mcp-protocol-version'] = _MCP_CLIENT_MODERN_PROTOCOL
        return session
    try:
        return _initialize(session, url, handshake_timeout, max_bytes)
    except _TooLarge as exc:
        session['error'] = str(exc)
        return session


def _try_discover(session: dict, url: str, timeout: float,
                  max_bytes: int | None) -> bool:
    """Probe `server/discover`; True only when the server names 2026-07-28.

    Any other answer — a JSON-RPC error, a non-200 status, a body that does
    not parse, a network miss — is a legacy server, not a failure: the
    `initialize` handshake follows.
    """
    headers = dict(session['headers'])
    headers['mcp-protocol-version'] = _MCP_CLIENT_MODERN_PROTOCOL
    headers['mcp-method'] = 'server/discover'
    params = {'_meta': _meta_envelope(_MCP_CLIENT_MODERN_PROTOCOL)}
    try:
        status, _resp_headers, body = _post(url, {'jsonrpc': '2.0', 'id': 0,
                                                  'method': 'server/discover',
                                                  'params': params},
                                            headers, timeout, max_bytes)
    except Exception:
        return False
    if status == 401:
        session['error'] = _status_message(401, _resp_headers)
        session['stateless'] = True
        return True  # a 401 says "sign in", not "try the old way"
    if status != 200:
        return False
    try:
        parsed = _parse_jsonrpc(body, 0)
    except (ValueError, TypeError):
        return False
    result = parsed.get('result') if isinstance(parsed, dict) else None
    supported = result.get('supportedVersions') if isinstance(result, dict) else None
    if isinstance(supported, list) and _MCP_CLIENT_MODERN_PROTOCOL in supported:
        session['version'] = _MCP_CLIENT_MODERN_PROTOCOL
        session['stateless'] = True
        return True
    return False


def _initialize(session: dict, url: str, timeout: float,
                max_bytes: int | None) -> dict:
    """The classic handshake: initialize, adopt the version, notify if a session exists."""
    headers = dict(session['headers'])
    headers['mcp-protocol-version'] = _MCP_CLIENT_PROTOCOL
    init = {'jsonrpc': '2.0', 'id': 0, 'method': 'initialize', 'params': {
        'protocolVersion': _MCP_CLIENT_PROTOCOL,
        'clientInfo': {'name': 'clacoto', 'version': '1'}, 'capabilities': {}}}
    status, resp_headers, body = _post(url, init, headers, timeout, max_bytes)
    if status != 200:
        session['error'] = _status_message(status, resp_headers)
        return session
    session['session_id'] = resp_headers.get('mcp-session-id') or None
    try:
        parsed = _parse_jsonrpc(body, 0)
    except (ValueError, TypeError):
        parsed = {}
    result = parsed.get('result') if isinstance(parsed, dict) else None
    if isinstance(result, dict) and isinstance(result.get('protocolVersion'), str):
        session['version'] = result['protocolVersion']
    session['headers'] = dict(headers)
    session['headers']['mcp-protocol-version'] = session['version']
    if session['session_id']:
        session['headers']['mcp-session-id'] = session['session_id']
        notify = {'jsonrpc': '2.0', 'method': 'notifications/initialized'}
        _post(url, notify, session['headers'], timeout, max_bytes)
    return session


def _request(session: dict, url: str, method: str, params: dict,
             *, timeout: float, max_bytes: int | None) -> dict:
    """One method request on a negotiated session; returns the parsed JSON-RPC message."""
    if session['stateless']:
        params = {**params, '_meta': _meta_envelope(session['version'])}
    headers = dict(session['headers'])
    headers['mcp-protocol-version'] = session['version']
    if session['stateless']:
        # 2026-07-28 Streamable HTTP: Mcp-Method on every POST, Mcp-Name for
        # tools/call (params.name) — the header must mirror the body.
        headers.update(_method_headers(method, params))
    status, resp_headers, body = _post(url, {'jsonrpc': '2.0', 'id': 1,
                                             'method': method, 'params': params},
                                       headers, timeout, max_bytes)
    if status != 200:
        raise _HttpStatus(_status_message(status, resp_headers))
    try:
        return _parse_jsonrpc(body, 1)
    except (ValueError, TypeError) as exc:
        raise _HttpStatus(f'not a JSON-RPC answer: {exc}') from exc


def _method_headers(method: str, params: dict) -> dict:
    """The 2026-07-28 `Mcp-Method` / `Mcp-Name` headers for one request."""
    headers = {'mcp-method': method}
    name = params.get('name') or params.get('uri')
    if name and method in ('tools/call', 'resources/read', 'prompts/get'):
        headers['mcp-name'] = _header_encode_value(str(name))
    return headers


def _header_encode_value(value: str) -> str:
    """A header-safe value, or the `=?base64?…?=` sentinel for non-plain-ASCII.

    Plain visible ASCII (0x21–0x7E, space, tab) passes through; anything else —
    non-ASCII, control characters, leading/trailing whitespace, or a value that
    already looks like the sentinel — is Base64 of its UTF-8 bytes.
    """
    if value and all(0x21 <= ord(ch) <= 0x7E or ch in ' \t' for ch in value) \
            and value == value.strip() \
            and not (value.startswith('=?base64?') and value.endswith('?=')):
        return value
    return f'=?base64?{base64.b64encode(value.encode()).decode()}?='


def _meta_envelope(version: str) -> dict:
    """The 2026-07-28 per-request `_meta` envelope for a client request."""
    return {_MCP_CLIENT_META_VERSION: version,
            _MCP_CLIENT_META_CLIENT_INFO: {'name': 'clacoto', 'version': '1'},
            _MCP_CLIENT_META_CAPABILITIES: {}}


def _post(url: str, payload: dict, headers: dict, timeout: float,
          max_bytes: int | None) -> tuple[int, dict, str]:
    """One POST; returns (status, lower-cased headers, body text).

    An HTTP status is a value, not an exception: `urllib` raises `HTTPError`
    for 401 and friends, and the 401 message needs its `WWW-Authenticate`.
    """
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers=headers, method='POST')
    try:
        with _open(req, timeout=timeout) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, \
                _read_capped(resp, max_bytes).decode('utf-8', 'replace')
    except urllib.error.HTTPError as resp:
        return resp.code, {k.lower(): v for k, v in resp.headers.items()}, \
            _read_capped(resp, max_bytes).decode('utf-8', 'replace')


def _read_capped(resp, max_bytes: int | None) -> bytes:
    """Read a response in chunks, refusing a body past the ceiling."""
    limit = MCP_CLIENT_MAX_BYTES if max_bytes is None else max_bytes
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = resp.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise _TooLarge(f'response over {limit} bytes')
        chunks.append(chunk)
    return b''.join(chunks)


def _status_message(status: int, headers: dict) -> str:
    """A human sentence for an HTTP status; a 401 names its resource_metadata."""
    if status == 401:
        match = re.search(r'resource_metadata="([^"]+)"',
                          headers.get('www-authenticate', ''))
        if match:
            return f'401 Unauthorized: sign in with OAuth — resource_metadata: {match.group(1)}'
        return '401 Unauthorized: no API key or token was accepted'
    if status in (301, 302, 303, 307, 308):
        location = headers.get('location', '')
        parsed = urllib.parse.urlparse(location)
        origin = f'{parsed.scheme}://{parsed.netloc}' if parsed.netloc else location
        return f'HTTP {status}: redirected to {origin} — not followed, the headers stayed home'
    return f'HTTP {status}'


def _input_required_message(result: dict) -> str:
    """A stateless server asking for input (sampling/elicitation/roots) — say so, readably."""
    requests = result.get('inputRequests') if isinstance(result, dict) else None
    if isinstance(requests, dict) and requests:
        return 'the server needs input first (' + ', '.join(sorted(requests)) + \
            ') — this client does not answer elicitation or sampling'
    return 'the server needs input first (resultType input_required) — this client does not answer it'


def _method_timeout(timeout: float | None) -> float:
    return timeout if timeout is not None else MCP_CLIENT_METHOD_TIMEOUT


def _parse_jsonrpc(raw: str, request_id) -> dict:
    """The answer with `request_id` from a JSON body or an SSE stream.

    SSE frames may carry notifications before the answer; only a frame whose
    `id` matches counts (a frame without an id is the answer when nothing
    matches). Plain JSON parses as-is.
    """
    candidates = []
    if 'data:' in raw:
        candidates = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith('data:')]
    if not candidates:
        candidates = [raw.strip()] if raw.strip() else []
    parsed = []
    for text in candidates:
        if not text:
            continue
        parsed.append(json.loads(text))
    for message in parsed:
        if isinstance(message, dict) and message.get('id') == request_id:
            return message
    for message in parsed:
        if isinstance(message, dict) and ('result' in message or 'error' in message):
            return message
    return parsed[0] if parsed else {}


def _body(raw: str) -> str:
    """Only the `data:` lines of an SSE stream; a plain body passes through."""
    out = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith('data:')]
    return '\n'.join(out) if out else raw
