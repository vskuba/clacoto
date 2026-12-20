"""Tests of `uvicorn_mirror`: a copy of the page as an origin — offline, over a local port.

The panel is substituted solidly (`_body_and_origin`/`uvicorn_panel_client`), the test
never goes outside: the mirror listens on 127.0.0.1 at an ephemeral port, and requests to
it are a process talking to itself. Checked are the JS probe's wrapper, awaiting a
coroutine from synchronous and from asynchronous code, serving the copy's body by its path
and the proxy with all methods — together with `content-type` (without it the panel
answers 422 to a perfectly working handler).
"""
import asyncio
import contextlib
import urllib.error
import urllib.request

import httpx
import pytest

import clacoto_tools.uvicorn_.uvicorn_mirror as mirror
import clacoto_tools.uvicorn_.uvicorn_panel as panel_mod
from clacoto_tools.uvicorn_.uvicorn_mirror import uvicorn_mirror

HTML = '<html>COPY</html>'


# ————— the JS probe's wrapper —————

def test_uvicorn_mirror_script_delays_and_closes_promise():
    """A body without `return` is obliged to close the promise: without a sentinel `done` will not come."""
    script = mirror._script('document.title', 1500)
    assert script.startswith('await new Promise(r => setTimeout(r, 1500));')
    assert script.rstrip().endswith('return 1;')


def test_uvicorn_mirror_script_keeps_own_return():
    """A body with `return`/`done(` — without a sent-along sentinel: the probe has its own outcome."""
    assert mirror._script('return document.querySelectorAll("a").length', 0) \
        == 'return document.querySelectorAll("a").length'
    assert 'return 1' not in mirror._script('done(42)', 0)


def test_uvicorn_mirror_script_empty_body_still_resolves():
    """An empty body — a bare promise obliged to resolve: a sentinel is sent along."""
    assert 'return 1;' in mirror._script('', 0)


def test_uvicorn_mirror_script_without_settle_has_no_delay():
    """`settle=0` — not a word about setTimeout: the probe has nothing to wait for."""
    assert 'setTimeout' not in mirror._script('return 2', 0)


# ————— awaiting a coroutine —————

def test_uvicorn_mirror_run_sync_from_plain_code():
    """From synchronous code — a bare asyncio.run, the result in place."""
    async def work():
        return 42
    assert mirror._run_sync(work()) == 42


def test_uvicorn_mirror_run_sync_inside_running_loop():
    """From a living loop a bare asyncio.run dies with "cannot be called from a running
    loop" — the coroutine goes off to its own thread, the result comes back here."""
    async def work():
        await asyncio.sleep(0)
        return 7
    async def caller():
        return mirror._run_sync(work())
    assert asyncio.run(caller()) == 7


def test_uvicorn_mirror_run_sync_reraises_in_loop():
    """A coroutine's refusal arrives to the caller as a refusal, and does not fizzle out in the thread."""
    async def work():
        raise ValueError('bad inside')
    async def caller():
        return mirror._run_sync(work())
    with pytest.raises(ValueError):
        asyncio.run(caller())


def test_uvicorn_mirror_body_and_origin_fetches_page_fresh(monkeypatch):
    """The copy is taken in one go: the page (with the query!), origin without a slash, the cookie."""
    made = _panel(monkeypatch)
    body, origin, cookies = asyncio.run(
        mirror._body_and_origin('/admin/x?tab=2', 'http://ignored:1'))
    assert body == HTML and origin == 'http://127.0.0.1:8011'
    client = made[0][0]
    assert client.calls == [('GET', '/admin/x?tab=2')] and client.closed


def test_uvicorn_mirror_serves_copy_at_its_own_path(monkeypatch):
    """The copy's body is served by its path (a query is no hindrance), the address — with the query."""
    _copy(monkeypatch, [])
    with uvicorn_mirror('/admin/x?tab=2') as url:
        assert url.startswith('http://127.0.0.1:')
        assert url.endswith('/admin/x?tab=2')
        with urllib.request.urlopen(url, timeout=5) as r:
            assert r.read().decode('utf-8') == HTML
            assert r.headers['content-type'].startswith('text/html')
        other = _origin_of(url) + '/admin/x?tab=9'
        with urllib.request.urlopen(other, timeout=5) as r:
            assert r.read().decode('utf-8') == HTML       # the query is not part of the copy's path


def test_uvicorn_mirror_proxies_the_rest_with_content_type(monkeypatch):
    """Everything else — to the panel by any method; a POST carries content-type:
    without it the panel does not undertake to parse JSON and answers 422 to a working handler."""
    apis = []
    _copy(monkeypatch, apis)
    with uvicorn_mirror('/p') as url:
        root = _origin_of(url)
        with urllib.request.urlopen(root + '/static/a.js', timeout=5) as r:
            assert (r.status, r.read()) == (201, b'{"ok": 1}')
            assert r.headers['content-type'] == 'application/json'
        req = urllib.request.Request(root + '/api/save', data=b'{"a":1}',
                                     headers={'content-type': 'application/json'})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 201
    (api,) = apis
    assert api.init['base_url'] == 'http://127.0.0.1:1'    # the proxy strikes at the copy's origin
    assert api.calls[0] == ('GET', '/static/a.js', None, None)
    method, path, content, headers = api.calls[1]
    assert (method, path, content) == ('POST', '/api/save', b'{"a":1}')
    assert headers == {'content-type': 'application/json'}


def test_uvicorn_mirror_dead_panel_answers_502(monkeypatch):
    """The panel died between taking the copy and the request — 502, not a connection break."""
    apis = []
    _copy(monkeypatch, apis)
    code = None
    with uvicorn_mirror('/p') as url:
        try:
            urllib.request.urlopen(_origin_of(url) + '/api/dead', timeout=5)
        except urllib.error.HTTPError as e:
            code = e.code
    assert code == 502


def test_uvicorn_mirror_closes_proxy_on_exit(monkeypatch):
    """Leaving the mirror closes the logged-in client: connections do not leak."""
    apis = []
    _copy(monkeypatch, apis)
    with uvicorn_mirror('/p') as url:
        urllib.request.urlopen(_origin_of(url) + '/static/a.js', timeout=5)
    assert apis[0].closed


# ————— the copy of the page —————

class _PanelClient:
    def __init__(self, body=HTML):
        self.base_url = 'http://127.0.0.1:8011/'
        self.cookies = httpx.Cookies()
        self.body = body
        self.calls = []
        self.closed = False

    async def request(self, method, path):
        self.calls.append((method, path))
        return type('_R', (), {'text': self.body})()

    async def aclose(self):
        self.closed = True


def _panel(monkeypatch, body=HTML):
    """The login to the panel substituted: the origin address and the copy's body — no network."""
    made = []
    async def fake_client(base='', user='', password=''):
        client = _PanelClient(body)
        made.append((client, base, user, password))
        return client
    monkeypatch.setattr(panel_mod, 'uvicorn_panel_client', fake_client)
    return made


class _Api:
    """A stand-in for the httpx.Client with which the mirror proxies to the panel."""

    def __init__(self, **kw):
        self.init = kw
        self.calls = []
        self.closed = False

    def request(self, method, path, content=None, headers=None):
        self.calls.append((method, path, content, headers))
        if '/dead' in path:
            raise httpx.ConnectError('the panel is dead')
        return type('_R', (), {'status_code': 201, 'content': b'{"ok": 1}',
                               'headers': {'content-type': 'application/json'}})()

    def close(self):
        self.closed = True


def _copy(monkeypatch, apis, body=HTML, origin='http://127.0.0.1:1'):
    """A mirror over a copy: the origin panel unreachable, the proxy a stand-in."""
    async def fake_body(page, base, user='', password=''):
        return body, origin, httpx.Cookies()
    monkeypatch.setattr(mirror, '_body_and_origin', fake_body)

    def factory(**kw):
        api = _Api(**kw)
        apis.append(api)
        return api
    monkeypatch.setattr(mirror.httpx, 'Client', factory)


def _origin_of(url):
    return 'http://127.0.0.1:' + url.split('/')[2].split(':')[1]
