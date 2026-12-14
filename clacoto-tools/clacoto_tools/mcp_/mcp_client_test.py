"""Tests for the MCP streamable-HTTP client: handshake, SSE parsing, response shapes — without network.

`urllib.request.urlopen` is replaced by a fake server: it records the JSON-RPC
requests it receives (method, id, headers) to a log and answers with whatever
we put in the "method → body" table. No network is opened; the address is a
deliberately nonexistent one.
"""
import json
import sys
import urllib.request
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import mcp_` trips over
# the sibling `mcp_.py`; we unfold the paths the way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

import pytest

from clacoto.mcp_.mcp_client import _body, mcp_client_call, mcp_client_tools

URL = 'https://mcp.invalid/mcp'
LIST_RESULT = {'tools': [{'name': 'echo', 'description': 'repeat'}]}


# ————— JSON-RPC sequence —————

def test_tools_flow_is_initialize_notify_then_list(monkeypatch):
    """The canonical MCP order: initialize → notifications/initialized → tools/list."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})})
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    got = mcp_client_tools(URL)

    assert [e['method'] for e in log] == ['initialize', 'notifications/initialized', 'tools/list']
    assert all(e['url'] == URL for e in log)
    assert log[0]['timeout'] == 20 and log[-1]['timeout'] == 30
    init = log[0]['payload']
    assert init['jsonrpc'] == '2.0' and init['id'] == 0
    assert init['params']['protocolVersion'] == '2025-06-18'
    assert 'id' not in log[1]['payload']  # notification without id — per the spec
    assert log[-1]['payload'] == {'jsonrpc': '2.0', 'id': 1,
                                  'method': 'tools/list', 'params': {}}
    assert got == {'tools': [{'name': 'echo', 'description': 'repeat'}]}


def test_call_flow_sends_name_and_arguments(monkeypatch):
    """tools/call carries {'name', 'arguments'} exactly as passed."""
    urlopen, log = _server({'tools/call': _json({'result': {'content': [{'text': '{"ok": 1}'}]}})})
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    got = mcp_client_call(URL, 'do', {'a': 1, 'b': 'text'})

    assert [e['method'] for e in log] == ['initialize', 'notifications/initialized', 'tools/call']
    assert log[-1]['payload']['params'] == {'name': 'do', 'arguments': {'a': 1, 'b': 'text'}}
    assert got == {'ok': 1}


def test_session_id_appears_only_after_initialize(monkeypatch):
    """The `Mcp-Session-Id` from the initialize reply must go out on every later request."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})}, sid='sid-9')
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    mcp_client_tools(URL)

    assert 'mcp-session-id' not in log[0]['headers']
    assert all(e['headers']['mcp-session-id'] == 'sid-9' for e in log[1:])


def test_server_without_session_id_skips_notification(monkeypatch):
    """The server gave no sid — no notification and no header with an empty sid either."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})}, sid=None)
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    mcp_client_tools(URL)

    assert [e['method'] for e in log] == ['initialize', 'tools/list']
    assert all('mcp-session-id' not in e['headers'] for e in log)


def test_headers_reach_every_request(monkeypatch):
    """Caller headers (key) and the mandatory content-type/accept — on every request."""
    urlopen, log = _server({'tools/list': _json({'result': LIST_RESULT})})
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    mcp_client_tools(URL, headers={'authorization': 'Bearer k'})

    for e in log:
        assert e['headers']['authorization'] == 'Bearer k'
        assert e['headers']['content-type'] == 'application/json'
        assert 'text/event-stream' in e['headers']['accept']


# ————— response parsing —————

def test_sse_frames_parsed(monkeypatch):
    """An SSE response (`event:` + `data:` lines) unfolds into JSON-RPC like an ordinary one."""
    body = 'event: message\ndata: ' + _json({'result': LIST_RESULT}) + '\n\n'
    urlopen, _ = _server({'tools/list': body})
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    assert mcp_client_tools(URL) == {'tools': LIST_RESULT['tools']}


def test_plain_json_body_parsed(monkeypatch):
    """A server that skips SSE answers with bare JSON — that is read too."""
    urlopen, _ = _server({'tools/list': _json({'result': LIST_RESULT})})
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    assert mcp_client_tools(URL) == {'tools': LIST_RESULT['tools']}


def test_tools_error_yields_empty_list(monkeypatch):
    """tools/list without result.tools (and on a JSON-RPC error) — an empty list, no crash."""
    urlopen, _ = _server({'tools/list': _json({'error': {'code': -32601}})})
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    assert mcp_client_tools(URL) == {'tools': []}


def test_call_text_json_parsed_text_kept(monkeypatch):
    """Tool text that is JSON? return the parse; not? return {'text': …} as is."""
    for text, expected in (('{"ok": true}', {'ok': True}),
                           ('Missing API key', {'text': 'Missing API key'})):
        urlopen, _ = _server({'tools/call': _json(
            {'result': {'content': [{'type': 'text', 'text': text}]}})})
        monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

        assert mcp_client_call(URL, 't', {}) == expected, text


def test_call_skips_non_dict_content_items(monkeypatch):
    """A content item that is not a dict does not crash the parse — it is simply absent."""
    urlopen, _ = _server({'tools/call': _json(
        {'result': {'content': ['junk string', {'text': 'ok'}]}})})
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    assert mcp_client_call(URL, 't', {}) == {'text': 'ok'}


def test_call_is_error_truncated_to_400(monkeypatch):
    """isError gives {'error': …} no longer than 400 characters: a content dump does not flood the caller."""
    result = {'isError': True, 'content': [{'text': 'x' * 2000}]}
    urlopen, _ = _server({'tools/call': _json({'result': result})})
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    got = mcp_client_call(URL, 't', {})

    assert got['error'] == str(result)[:400] and len(got['error']) == 400


def test_call_reports_rpc_level_error(monkeypatch):
    """`{'error': {'code': -32601, …}}` must reach the caller as {'error': …}."""
    urlopen, _ = _server({'tools/call': _json(
        {'error': {'code': -32601, 'message': 'Method not found'}})})
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)

    got = mcp_client_call(URL, 't', {})

    assert 'error' in got and 'text' not in got


# ————— SSE body parsing —————

def test_body_keeps_only_data_lines():
    """Only `data:` lines remain from an SSE stream, with their prefix and spacing."""
    assert _body('event: message\ndata: {"a": 1}\n\ndata:{"b": 2}\n') == '{"a": 1}\n{"b": 2}'


def test_body_without_data_lines_returns_raw():
    """Not a single `data:` line — this is not SSE, return the body as is."""
    assert _body('{"jsonrpc": "2.0"}') == '{"jsonrpc": "2.0"}'


# ————— fake server —————

def _json(payload) -> str:
    return json.dumps({'jsonrpc': '2.0', 'id': 1, **payload}, ensure_ascii=False)


class _Resp:
    def __init__(self, body='', headers=None):
        self._body = body.encode('utf-8') if isinstance(body, str) else body
        self.headers = headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _server(responses: dict, sid='sid-7'):
    """urlopen double: requests with their headers go to the log, replies come from the "method → body" table."""
    log = []

    def fake(req, timeout=None):
        payload = json.loads(req.data.decode('utf-8')) if req.data else {}
        log.append({'url': req.full_url, 'method': payload.get('method'),
                    'payload': payload, 'timeout': timeout,
                    'headers': {k.lower(): v for k, v in req.headers.items()}})
        method = payload.get('method')
        if method == 'initialize':
            headers = {'mcp-session-id': sid} if sid else {}
            return _Resp(_json({'id': 0, 'result': {
                'protocolVersion': '2025-06-18', 'serverInfo': {'name': 'fake'}}}), headers)
        if method == 'notifications/initialized':
            return _Resp('')
        return _Resp(responses[method])

    return fake, log
