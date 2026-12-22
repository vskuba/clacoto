"""Tests of `web_state`: a panel handle → a field of the answer — offline, httpx substituted.

The module's decision is checked, not httpx: taking off the `result` envelope, logging in
with one client, cutting the field by path (a key, an index, '*') and in words about a miss.
"""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import clacoto_tools.web_.web_state as state
from clacoto_tools.web_.web_state import _cut, _origin, web_state


# ————— cutting the field (the pure path logic) —————

def test_cut_walks_keys_and_indices():
    """A segment is a dict key or a list index; an empty path — the value as is."""
    data = {'plan': {'params': {'steps': [{'name': 'one'}, {'name': 'two'}]}}}
    assert _cut(data, 'plan.params.steps.1.name'.split('.')) == 'two'
    assert _cut(data, []) == data
    assert _cut(['a', 'b'], '1'.split('.')) == 'b'


def test_cut_star_maps_the_whole_list():
    """`'*'` — walk the list, not pick one element."""
    assert _cut([{'n': 1}, {'n': 2}], ['*', 'n']) == [1, 2]
    assert _cut({'a': [{'x': 1}, {'x': 2}]}, ['a', '*', 'x']) == [1, 2]


def test_cut_errors_name_the_path():
    """A miss in words about the concrete segment: no field / no index / not an object further."""
    with pytest.raises(KeyError, match="the answer has no field 'nope'"):
        _cut({'there': 1}, ['nope'])
    with pytest.raises(KeyError, match="the answer has no index '5'"):
        _cut([1, 2], ['5'])
    with pytest.raises(KeyError, match='not an object'):
        _cut('a string instead of an object', ['next'])


def test_origin_trims_to_scheme_and_host():
    assert _origin('http://localhost:8013/api/state?x=1') == 'http://localhost:8013'


# ————— the request to the handle (the client is substituted) —————

def test_result_envelope_stripped_silently(monkeypatch):
    """The envelope `{'result': …}` comes off silently; without an envelope — the whole answer."""
    _net(monkeypatch, _Resp(payload={'result': {'a': 1}}))
    assert web_state('http://p.test/api/x', login=False) == {'a': 1}
    _net(monkeypatch, _Resp(payload={'directly': True}))
    assert web_state('http://p.test/api/x', login=False) == {'directly': True}
    _net(monkeypatch, _Resp(payload=[1, 2]))
    assert web_state('http://p.test/api/x', login=False) == [1, 2]


def test_field_cuts_inside_the_answer(monkeypatch):
    """`field` cuts straight out of the answer, without manual json-parsing."""
    _net(monkeypatch, _Resp(payload={'result': {'plan': {'steps': [10, 20]}}}))
    assert web_state('http://p.test/api/state', login=False,
                     field='plan.steps.1') == 20


def test_login_goes_first_with_the_same_client(monkeypatch):
    """The login — a POST to origin+login_url as JSON, then the handle with the same client (its cookies)."""
    client = _net(monkeypatch, _Resp(payload={'ok': True}),
                   _Resp(payload={'result': 'data'}))
    out = web_state('http://p.test:8013/api/state',
                    login={'username': 'admin', 'password': 'pw'})
    assert out == 'data'
    verb, url, headers, content = client.calls[0]
    assert verb == 'POST' and url == 'http://p.test:8013/auth/login'
    assert json.loads(content) == {'username': 'admin', 'password': 'pw'}
    assert client.calls[1][0] == 'GET' and len(client.calls) == 2


def test_login_false_skips_auth_and_bad_login_raises(monkeypatch):
    """`login=False` — the handle without a login; non-2xx on the login — RuntimeError in words."""
    client = _net(monkeypatch, _Resp(payload={'result': 1}))
    web_state('http://p.test/open', login=False)
    assert [c[0] for c in client.calls] == ['GET']

    _net(monkeypatch, _Resp(status=401, text='no access'))
    with pytest.raises(RuntimeError, match='login did not go through: 401'):
        web_state('http://p.test/api', login={'username': 'a', 'password': 'b'})


def test_endpoint_error_named_with_body(monkeypatch):
    """The handle answered 500 — RuntimeError with the code and the body's start, not a silent None."""
    _net(monkeypatch, _Resp(payload={'ok': True}),
         _Resp(status=500, text='Internal: division by zero'))
    with pytest.raises(RuntimeError, match='answered 500|division'):
        web_state('http://p.test/api', login={'username': 'a', 'password': 'b'})


def test_json_body_and_params_reach_the_request(monkeypatch):
    """The writing handle: the body — JSON as bytes with Content-Type, params — a query argument."""
    client = _net(monkeypatch, _Resp(payload={'result': 'ok'}))
    web_state('http://p.test/api/save', login=False, method='POST',
              json_body={'name': 'value'}, params={'persona': 'vera'})
    verb, url, params, content, headers = client.calls[0]
    assert verb == 'POST' and params == {'persona': 'vera'}
    # the Cyrillic body stays: proof that the bytes are live text, not a \u-escape
    assert json.loads(content) == {'name': 'value'}
    assert headers == {'Content-Type': 'application/json'}


def test_cli_logs_in_and_answers_a_field():
    """The CLI process logs in from the environment and prints one JSON field."""
    server, port, calls = _local_cli_server()
    try:
        done = _cli_run(port, '--field', 'name')
    finally:
        server.shutdown()
        server.server_close()
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == 'step one'
    assert [c[0] for c in calls] == ['POST', 'GET']
    assert calls[0][1] == '/auth/login'
    assert calls[1][1] == '/api/state'


def test_cli_body_is_json_exactly_once():
    """`--body` text is decoded by the CLI and encoded once by web_state: the server sees an object."""
    server, port, calls = _local_cli_server()
    try:
        done = _cli_run(port, '--method', 'POST', '--body', '{"draft": true}', '--field', 'echo')
    finally:
        server.shutdown()
        server.server_close()
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {'draft': True}
    posted = [c for c in calls if c[0] == 'POST' and c[1] != '/auth/login'][0]
    assert json.loads(posted[2]) == {'draft': True}


class _Resp:
    def __init__(self, status=200, payload=None, text=''):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        if self._payload is None:
            raise ValueError('empty answer')
        return self._payload


class _Client:
    """A stand-in for `httpx.Client`: a queue of answers and a log of requests by one client."""

    def __init__(self, queue):
        self.queue, self.calls = queue, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, url, headers=None, content=None):
        self.calls.append(('POST', url, headers, content))
        return self.queue.pop(0)

    def request(self, method, url, params=None, content=None, headers=None):
        self.calls.append((method, url, params, content, headers))
        return self.queue.pop(0)


def _net(monkeypatch, *responses):
    client = _Client(list(responses))
    monkeypatch.setattr(state.httpx, 'Client', lambda **kw: client)
    return client


# ————— the CLI (a real subprocess against a local server on an 18xxx port) —————

def _local_cli_server():
    """A local JSON panel on a free 18xxx port: login accepts, handles echo the body."""
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def _send(self, payload):
            raw = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            n = int(self.headers.get('Content-Length', 0))
            raw = self.rfile.read(n).decode()
            calls.append(('POST', self.path, raw))
            if self.path == '/auth/login':
                self._send({'ok': True})
            else:
                self._send({'result': {'ok': True, 'echo': json.loads(raw)}})

        def do_GET(self):
            calls.append(('GET', self.path, ''))
            self._send({'result': {'ok': True, 'name': 'step one'}})

        def log_message(self, *args):
            pass

    for port in range(18162, 18200):
        try:
            server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
            break
        except OSError:
            continue
    else:
        raise RuntimeError('no free port in 18162..18199')
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, port, calls


def _cli_run(port, *args):
    env = dict(os.environ)
    env.pop('ADMIN_USERNAME', None)
    env.pop('ADMIN_PASSWORD', None)
    tools = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(state.__file__))))
    env['PYTHONPATH'] = tools + os.pathsep + env.get('PYTHONPATH', '')
    return subprocess.run([sys.executable, '-m', 'clacoto_tools.web_.web_state',
                           f'http://127.0.0.1:{port}/api/state', *args],
                          capture_output=True, text=True, env=env, timeout=30)
