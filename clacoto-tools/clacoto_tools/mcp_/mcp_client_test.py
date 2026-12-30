"""Tests for the MCP streamable-HTTP client: handshake, SSE parsing, response shapes.

`urllib.request.urlopen` is replaced by a fake server: it records the JSON-RPC
requests it receives (method, id, headers) to a log and answers with whatever
we put in the "method → body" table. No network is opened; the address is a
deliberately nonexistent one. One test runs the kit's own server over real
localhost HTTP through uvicorn instead.
"""
import io
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import clacoto_tools.path  # noqa: F401

import pytest

import importlib

import clacoto_tools.mcp_.mcp_client as client
import clacoto_tools.mcp_.mcp_publish as publish
from clacoto_tools.mcp_.mcp_client import _body, mcp_client_call, mcp_client_tools

URL = 'https://mcp.invalid/mcp'
LIST_RESULT = {'tools': [{'name': 'echo', 'description': 'repeat'}]}


# ————— JSON-RPC sequence —————

def test_tools_flow_is_initialize_notify_then_list(monkeypatch):
    """Legacy server: discover probe, then initialize → notifications/initialized → tools/list."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})})
    monkeypatch.setattr(client, '_open', urlopen)

    got = mcp_client_tools(URL)

    assert [e['method'] for e in log] == ['server/discover', 'initialize',
                                          'notifications/initialized', 'tools/list']
    assert all(e['url'] == URL for e in log)
    assert log[0]['timeout'] == 20 and log[-1]['timeout'] == 30
    assert log[0]['headers']['mcp-protocol-version'] == '2026-07-28'
    assert log[0]['payload']['params']['_meta']['io.modelcontextprotocol/protocolVersion'] == '2026-07-28'
    init = log[1]['payload']
    assert init['jsonrpc'] == '2.0' and init['id'] == 0
    assert init['params']['protocolVersion'] == '2025-06-18'
    assert 'id' not in log[2]['payload']  # notification without id — per the spec
    assert log[-1]['payload'] == {'jsonrpc': '2.0', 'id': 1,
                                  'method': 'tools/list', 'params': {}}
    assert got == {'tools': [{'name': 'echo', 'description': 'repeat'}]}


def test_negotiated_version_reaches_the_header(monkeypatch):
    """The server answers 2025-11-25: later requests carry it in the header, not the offer."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})},
                           answered_version='2025-11-25')
    monkeypatch.setattr(client, '_open', urlopen)

    mcp_client_tools(URL)

    assert log[1]['headers']['mcp-protocol-version'] == '2025-06-18'  # the offer
    assert all(e['headers']['mcp-protocol-version'] == '2025-11-25' for e in log[2:])


def test_modern_requests_carry_method_and_name_headers(monkeypatch):
    """2026-07-28: every POST has Mcp-Method, tools/call also Mcp-Name, Accept lists both."""
    urlopen, log = _server({'tools/call': _json({'result': {'content': [{'text': '1'}]}})},
                           modern=True, strict_modern=True)
    monkeypatch.setattr(client, '_open', urlopen)

    mcp_client_call(URL, 'do_thing', {})

    assert log[0]['headers']['mcp-method'] == 'server/discover'
    assert log[-1]['headers']['mcp-method'] == 'tools/call'
    assert log[-1]['headers']['mcp-name'] == 'do_thing'
    assert 'application/json' in log[-1]['headers']['accept']
    assert 'text/event-stream' in log[-1]['headers']['accept']


def test_modern_input_required_is_a_readable_error(monkeypatch):
    """resultType input_required (MRTR) is an error naming the input, not an empty result."""
    urlopen, _ = _server({'tools/call': _json({'result': {
        'resultType': 'input_required', 'inputRequests': {'elicitation-1': {'type': 'elicitation'}}}})},
        modern=True)
    monkeypatch.setattr(client, '_open', urlopen)

    got = mcp_client_call(URL, 'ask', {})

    assert 'error' in got and 'input' in got['error'].lower()


def test_importing_client_and_publish_leaves_default_opener_untouched():
    """Importing both modules must not install a global opener (redirects stay default)."""
    before = urllib.request._opener
    importlib.reload(client)
    importlib.reload(publish)
    assert urllib.request._opener is before


def test_redirect_is_not_followed_headers_stay_home(monkeypatch):
    """A 302 to another origin is reported, not followed — Authorization never leaves."""
    seen = []

    def fake(req, timeout=None):
        seen.append(req)
        return urllib.error.HTTPError(req.full_url, 302, 'Found',
                                      {'Location': 'http://localhost:9000/mcp'},
                                      io.BytesIO(b''))
    monkeypatch.setattr(client, '_open', fake)

    got = mcp_client_tools(URL, headers={'authorization': 'Bearer SECRET'})

    assert got['tools'] == []
    assert '302' in got['error'] and 'localhost:9000' in got['error']
    assert len(seen) == 2  # discover, then initialize — no third request to B


def test_stateless_server_skips_initialize_and_session(monkeypatch):
    """A 2026-07-28 server: discover adopts it, every request carries _meta, no session."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})}, modern=True)
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_tools(URL) == {'tools': LIST_RESULT['tools']}

    assert [e['method'] for e in log] == ['server/discover', 'tools/list']
    assert all('mcp-session-id' not in e['headers'] for e in log)
    assert all(e['headers']['mcp-protocol-version'] == '2026-07-28' for e in log)
    assert log[-1]['payload']['params']['_meta']['io.modelcontextprotocol/protocolVersion'] == '2026-07-28'
    assert log[-1]['payload']['params']['_meta']['io.modelcontextprotocol/clientInfo']['name'] == 'clacoto'


def test_call_flow_sends_name_and_arguments(monkeypatch):
    """tools/call carries {'name', 'arguments'} exactly as passed."""
    urlopen, log = _server({'tools/call': _json({'result': {'content': [{'text': '{"ok": 1}'}]}})})
    monkeypatch.setattr(client, '_open', urlopen)

    got = mcp_client_call(URL, 'do', {'a': 1, 'b': 'text'})

    assert [e['method'] for e in log] == ['server/discover', 'initialize',
                                          'notifications/initialized', 'tools/call']
    assert log[-1]['payload']['params'] == {'name': 'do', 'arguments': {'a': 1, 'b': 'text'}}
    assert got == {'ok': 1}


def test_session_id_appears_only_after_initialize(monkeypatch):
    """The `Mcp-Session-Id` from the initialize reply must go out on every later request."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})}, sid='sid-9')
    monkeypatch.setattr(client, '_open', urlopen)

    mcp_client_tools(URL)

    assert 'mcp-session-id' not in log[0]['headers']
    assert 'mcp-session-id' not in log[1]['headers']
    assert all(e['headers']['mcp-session-id'] == 'sid-9' for e in log[2:])


def test_server_without_session_id_skips_notification(monkeypatch):
    """The server gave no sid — no notification and no header with an empty sid either."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})}, sid=None)
    monkeypatch.setattr(client, '_open', urlopen)

    mcp_client_tools(URL)

    assert [e['method'] for e in log] == ['server/discover', 'initialize', 'tools/list']
    assert all('mcp-session-id' not in e['headers'] for e in log)


def test_headers_reach_every_request(monkeypatch):
    """Caller headers (key) and the mandatory content-type/accept — on every request."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})})
    monkeypatch.setattr(client, '_open', urlopen)

    mcp_client_tools(URL, headers={'authorization': 'Bearer k'})

    for e in log:
        assert e['headers']['authorization'] == 'Bearer k'
        assert e['headers']['content-type'] == 'application/json'
        assert 'text/event-stream' in e['headers']['accept']


def test_caller_timeout_replaces_the_defaults(monkeypatch):
    """An explicit timeout applies to the handshake and the method alike."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})})
    monkeypatch.setattr(client, '_open', urlopen)

    mcp_client_tools(URL, timeout=7)

    assert all(e['timeout'] == 7 for e in log)


def test_response_over_max_bytes_is_an_error_not_a_truncation(monkeypatch):
    """A body past max_bytes ends as {'error': …}, never as half a JSON document."""
    urlopen, _ = _server({'tools/call': _json({'result': {'content': [{'text': 'x' * 500}]}})})
    monkeypatch.setattr(client, '_open', urlopen)

    got = mcp_client_call(URL, 't', {}, max_bytes=50)

    assert got['error'].startswith('response over 50 bytes')


# ————— pagination and structured content —————

def test_tools_list_follows_next_cursor(monkeypatch):
    """tools/list pages until no nextCursor: every page's tools merge into one list."""
    pages = {
        'tools/list': _json({'result': {'tools': [{'name': 'first'}], 'nextCursor': 'page-2'}}),
        'tools/list#page-2': _json({'result': {'tools': [{'name': 'second'}]}}),
    }
    urlopen, log = _server(pages)
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_tools(URL) == {'tools': [{'name': 'first'}, {'name': 'second'}]}

    list_calls = [e for e in log if e['method'] == 'tools/list']
    assert list_calls[0]['payload']['params'] == {}
    assert list_calls[1]['payload']['params'] == {'cursor': 'page-2'}


def test_call_returns_structured_content_directly(monkeypatch):
    """A typed server result comes back as the structuredContent dict, text ignored."""
    result = {'structuredContent': {'id': 'n-1', 'body': 'buy milk'},
              'content': [{'type': 'text', 'text': '{"ignored": true}'}]}
    urlopen, _ = _server({'tools/call': _json({'result': result})})
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_call(URL, 'note_get', {'note_id': 'n-1'}) == {'id': 'n-1', 'body': 'buy milk'}


def test_call_is_error_wins_over_structured_content(monkeypatch):
    """isError is still the refusal shape even when a structured payload rides along."""
    result = {'isError': True, 'structuredContent': {'detail': 'nope'},
              'content': [{'text': 'No note.'}]}
    urlopen, _ = _server({'tools/call': _json({'result': result})})
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_call(URL, 't', {})['error'] == str(result)[:400]


# ————— 401 —————

def test_401_names_its_resource_metadata(monkeypatch):
    """A 401 on the handshake stops the flow with a readable sign-in message."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})},
                           status_401='https://mcp.example.test/.well-known/oauth-protected-resource')
    monkeypatch.setattr(client, '_open', urlopen)

    got = mcp_client_tools(URL)

    assert got == {'tools': [], 'error': '401 Unauthorized: sign in with OAuth — '
                                         'resource_metadata: https://mcp.example.test/.well-known/oauth-protected-resource'}
    assert [e['method'] for e in log] == ['server/discover']  # no initialize after a 401


def test_401_without_metadata_says_so_plainly(monkeypatch):
    """A bare 401 (no WWW-Authenticate) is still readable, not an exception."""
    urlopen, _ = _server({'tools/call': _json({'result': {'content': [{'text': 'ok'}]}})},
                         status_401=None)
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_call(URL, 't', {}) == {'error': '401 Unauthorized: no API key or token was accepted'}


# ————— response parsing —————

def test_sse_frames_parsed(monkeypatch):
    """An SSE response (`event:` + `data:` lines) unfolds into JSON-RPC like an ordinary one."""
    body = 'event: message\ndata: ' + _json({'result': LIST_RESULT}) + '\n\n'
    urlopen, _ = _server({'tools/list': body})
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_tools(URL) == {'tools': LIST_RESULT['tools']}


def test_sse_skips_a_notification_before_the_answer(monkeypatch):
    """SSE frames may carry a notification first; only the frame with the id counts."""
    body = ('event: message\ndata: ' + json.dumps({'jsonrpc': '2.0', 'method': 'ping'}) + '\n\n'
            'event: message\ndata: ' + _json({'result': LIST_RESULT}) + '\n\n')
    urlopen, _ = _server({'tools/list': body})
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_tools(URL) == {'tools': LIST_RESULT['tools']}


def test_plain_json_body_parsed(monkeypatch):
    """A server that skips SSE answers with bare JSON — that is read too."""
    urlopen, _ = _server({'tools/list': _json({'result': LIST_RESULT})})
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_tools(URL) == {'tools': LIST_RESULT['tools']}


def test_tools_error_yields_empty_list(monkeypatch):
    """tools/list without result.tools (and on a JSON-RPC error) — an empty list, no crash."""
    urlopen, _ = _server({'tools/list': _json({'error': {'code': -32601}})})
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_tools(URL) == {'tools': []}


def test_call_text_json_parsed_text_kept(monkeypatch):
    """Tool text that is JSON? return the parse; not? return {'text': …} as is."""
    for text, expected in (('{"ok": true}', {'ok': True}),
                           ('Missing API key', {'text': 'Missing API key'})):
        urlopen, _ = _server({'tools/call': _json(
            {'result': {'content': [{'type': 'text', 'text': text}]}})})
        monkeypatch.setattr(client, '_open', urlopen)

        assert mcp_client_call(URL, 't', {}) == expected, text


def test_call_skips_non_dict_content_items(monkeypatch):
    """A content item that is not a dict does not crash the parse — it is simply absent."""
    urlopen, _ = _server({'tools/call': _json(
        {'result': {'content': ['junk string', {'text': 'ok'}]}})})
    monkeypatch.setattr(client, '_open', urlopen)

    assert mcp_client_call(URL, 't', {}) == {'text': 'ok'}


def test_call_is_error_truncated_to_400(monkeypatch):
    """isError gives {'error': …} no longer than 400 characters: a content dump does not flood the caller."""
    result = {'isError': True, 'content': [{'text': 'x' * 2000}]}
    urlopen, _ = _server({'tools/call': _json({'result': result})})
    monkeypatch.setattr(client, '_open', urlopen)

    got = mcp_client_call(URL, 't', {})

    assert got['error'] == str(result)[:400] and len(got['error']) == 400


def test_call_reports_rpc_level_error(monkeypatch):
    """`{'error': {'code': -32601, …}}` must reach the caller as {'error': …}."""
    urlopen, _ = _server({'tools/call': _json(
        {'error': {'code': -32601, 'message': 'Method not found'}})})

    monkeypatch.setattr(client, '_open', urlopen)

    got = mcp_client_call(URL, 't', {})

    assert 'error' in got and 'text' not in got


# ————— SSE body parsing —————

def test_body_keeps_only_data_lines():
    """Only `data:` lines remain from an SSE stream, with their prefix and spacing."""
    assert _body('event: message\ndata: {"a": 1}\n\ndata:{"b": 2}\n') == '{"a": 1}\n{"b": 2}'


def test_body_without_data_lines_returns_raw():
    """Not a single `data:` line — this is not SSE, return the body as is."""
    assert _body('{"jsonrpc": "2.0"}') == '{"jsonrpc": "2.0"}'


# ————— live: the kit's own server over real localhost HTTP —————

def test_live_kit_server_over_localhost_http():
    """mcp_client against a mounted kit server on a real socket: list, structured call, bad key."""
    import uvicorn
    from fastapi import FastAPI

    from clacoto_tools.mcp_.mcp_auth import mcp_auth_verifier_new
    from clacoto_tools.mcp_.mcp_error import McpToolError
    from clacoto_tools.mcp_.mcp_server import mcp_server_mount, mcp_server_new
    from clacoto_tools.mcp_.mcp_tool import mcp_tool_add

    def note_get(note_id: str) -> dict[str, Any]:
        """Read one note by its id."""
        if note_id != 'n-1':
            raise McpToolError("No note. Available ids: n-1.")
        return {'id': note_id, 'body': 'buy milk'}

    server = mcp_server_new('client-live', '0.1', hosts=['127.0.0.1'],
                            verifier=mcp_auth_verifier_new(
                                lambda k: {'id': 'owner'} if k == 'k-live' else None))
    mcp_tool_add(server, note_get, title='Get a note', read_only=True)
    app = FastAPI()
    mcp_server_mount(app, server)
    config = uvicorn.Config(app, host='127.0.0.1', port=0, log_level='error')
    live = uvicorn.Server(config)
    thread = threading.Thread(target=live.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 20
        while not live.started:
            assert time.time() < deadline, 'uvicorn did not start in time'
            time.sleep(0.05)
        port = live.servers[0].sockets[0].getsockname()[1]
        url = f'http://127.0.0.1:{port}/mcp'
        listed = mcp_client_tools(url, headers={'authorization': 'Bearer k-live'})
        anonymous = mcp_client_tools(url)
        called = mcp_client_call(url, 'note_get', {'note_id': 'n-1'},
                                 headers={'authorization': 'Bearer k-live'})
    finally:
        live.should_exit = True
        thread.join(timeout=20)
    assert [t['name'] for t in listed['tools']] == ['note_get']
    assert anonymous['tools'] == [] and 'error' in anonymous
    assert called == {'id': 'n-1', 'body': 'buy milk'}


# ————— fake server —————

def _json(payload) -> str:
    return json.dumps({'jsonrpc': '2.0', 'id': 1, **payload}, ensure_ascii=False)


class _Resp:
    def __init__(self, body='', headers=None, status=200):
        self._body = body.encode('utf-8') if isinstance(body, str) else body
        self._pos = 0
        self.headers = headers or {}
        self.status = status

    def read(self, size=-1):
        if size is None or size < 0:
            chunk, self._pos = self._body[self._pos:], len(self._body)
            return chunk
        chunk = self._body[self._pos:self._pos + size]
        self._pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _server(responses: dict, sid='sid-7', modern=False, answered_version='2025-06-18',
            status_401='unset', strict_modern=False):
    """urlopen double: requests with their headers go to the log, replies come from the "method → body" table.

    `modern=True` answers `server/discover` with 2026-07-28 supported, so the
    client goes stateless; otherwise discover answers a JSON-RPC error and the
    client falls back to `initialize` at `answered_version`. `status_401` set
    to a string (a resource_metadata URL) or None makes every request raise
    urllib's HTTPError 401; the 'unset' default means no 401 at all.
    """
    log = []

    def fake(req, timeout=None):
        payload = json.loads(req.data.decode('utf-8')) if req.data else {}
        headers = {k.lower(): v for k, v in req.headers.items()}
        log.append({'url': req.full_url, 'method': payload.get('method'),
                    'payload': payload, 'timeout': timeout, 'headers': headers})
        if strict_modern:
            assert headers['mcp-method'] == payload.get('method')
            assert 'application/json' in headers['accept']
            assert 'text/event-stream' in headers['accept']
            if payload.get('method') == 'tools/call':
                assert headers['mcp-name'] == payload['params']['name']
            assert headers['mcp-protocol-version'] == \
                payload['params']['_meta']['io.modelcontextprotocol/protocolVersion']
        method = payload.get('method')
        if status_401 != 'unset':
            headers = {}
            if status_401:
                headers = {'WWW-Authenticate': f'Bearer resource_metadata="{status_401}"'}
            return _http_error(req, headers)
        if method == 'server/discover':
            if modern:
                return _Resp(_json({'id': 0, 'result': {
                    'supportedVersions': ['2026-07-28'], 'resultType': 'complete',
                    'cacheScope': 'private', 'ttlMs': 0, 'capabilities': {}}}))
            return _Resp(_json({'id': 0, 'error': {'code': -32601, 'message': 'Method not found'}}))
        if method == 'initialize':
            headers = {'mcp-session-id': sid} if sid else {}
            return _Resp(_json({'id': 0, 'result': {
                'protocolVersion': answered_version, 'serverInfo': {'name': 'fake'}}}), headers)
        if method == 'notifications/initialized':
            return _Resp('')
        cursor = (payload.get('params') or {}).get('cursor')
        return _Resp(responses[f'{method}#{cursor}'] if cursor else responses[method])

    return fake, log


def _http_error(req, headers):
    """An HTTPError 401 whose body the client can read like any other response."""
    return urllib.error.HTTPError(req.full_url, 401, 'Unauthorized', headers, io.BytesIO(b''))
