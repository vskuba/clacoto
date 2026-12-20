"""Tests of `uvicorn_page`: rewriting root links and looking for a marker in what is served — offline.

The panel is substituted with `_page_client`/`_text_client` fixtures: what is checked is
exactly what the module was written for — that `href/src/action="/..."` and `url(/...)`
are rewritten to the panel's address (and relative and foreign addresses — not), that the
file name is taken from path, and that `serves` names the line number of the output.
"""
import asyncio
import httpx
import pytest

import clacoto_tools.uvicorn_.uvicorn_page as page_mod
from clacoto_tools.uvicorn_.uvicorn_page import uvicorn_page_capture, uvicorn_page_serves

ORIGIN = 'http://127.0.0.1:8011'


# ————— capture: rewriting links —————

def test_uvicorn_page_capture_rewrites_root_links(tmp_path, monkeypatch):
    """Root href/src/action/url resolve to the panel: otherwise the run loses assets."""
    html = ('<link href="/static/css/a.css"><img src="/img/b.png">'
            '<form action="/post"><style>.x{background:url(/img/bg.png)}</style>')
    _client_for(monkeypatch, _Resp(html))
    out = str(tmp_path / 'page.html')
    got = asyncio.run(uvicorn_page_capture('/admin/p', out=out))
    body = open(got, encoding='utf-8').read()
    assert f'href="{ORIGIN}/static/css/a.css"' in body
    assert f'src="{ORIGIN}/img/b.png"' in body
    assert f'action="{ORIGIN}/post"' in body
    assert f'url({ORIGIN}/img/bg.png)' in body
    assert '="/' not in body and 'url(/' not in body       # no root links left


def test_uvicorn_page_capture_keeps_foreign_and_relative_links(tmp_path, monkeypatch):
    """Foreign (http…), relative and fragment links are not rewritten: they are alive as is."""
    html = ('<a href="https://cdn.example/x.js">a</a>'
            '<a href="rel/z.css">c</a><a href="#top">d</a>'
            '<style>.y{background:url("img/tile.png")}</style>')
    _client_for(monkeypatch, _Resp(html))
    out = str(tmp_path / 'p.html')
    body = open(asyncio.run(uvicorn_page_capture('/p', out=out)), encoding='utf-8').read()
    for keep in ('href="https://cdn.example/x.js"',
                 'href="rel/z.css"', 'href="#top"', 'url("img/tile.png")'):
        assert keep in body


def test_uvicorn_page_capture_keeps_protocol_relative_links(tmp_path, monkeypatch):
    """The browser reads `//host/path` as another host — rewriting it to the panel is forbidden."""
    html = '<script src="//cdn.example/y.js"></script>'
    _client_for(monkeypatch, _Resp(html))
    out = str(tmp_path / 'p.html')
    body = open(asyncio.run(uvicorn_page_capture('/p', out=out)), encoding='utf-8').read()
    assert body == html


def test_uvicorn_page_capture_rewrites_quoted_css_url(tmp_path, monkeypatch):
    """`url("/x")` in quotes — the same root link: the quote is kept, the path — to the panel."""
    html = '.a{background:url("/i/one.png")}.b{background:url(\'/i/two.png\')}'
    _client_for(monkeypatch, _Resp(html))
    out = str(tmp_path / 'p.html')
    body = open(asyncio.run(uvicorn_page_capture('/p', out=out)), encoding='utf-8').read()
    assert f'url("{ORIGIN}/i/one.png")' in body
    assert f"url('{ORIGIN}/i/two.png')" in body


def test_uvicorn_page_capture_posts_json_body(tmp_path, monkeypatch):
    """A dict body arrives as JSON, a string — not: the page itself decides the format."""
    made = _client_for(monkeypatch, _Resp('<p>ok</p>'))
    asyncio.run(uvicorn_page_capture('/api/x', out=str(tmp_path / 'o.html'),
                                     method='POST', body={'a': 1}))
    [(method, path, kw)] = made[0].calls
    assert (method, path, kw['json']) == ('POST', '/api/x', {'a': 1})
    made = _client_for(monkeypatch, _Resp('<p>ok</p>'))
    asyncio.run(uvicorn_page_capture('/api/x', out=str(tmp_path / 'o.html'), body='raw text'))
    assert made[0].calls[0][2]['json'] is None


def test_uvicorn_page_capture_default_name_from_path(tmp_path, monkeypatch):
    """A file without `out`: the name — from the last piece of path, at the root — index, `?` dropped."""
    _client_for(monkeypatch, _Resp('<p>ok</p>'))
    monkeypatch.setattr(page_mod.tempfile, 'mkdtemp', lambda prefix='': str(tmp_path))
    assert asyncio.run(uvicorn_page_capture('/admin/photo/girls')).endswith('/girls.html')
    assert asyncio.run(uvicorn_page_capture('/')).endswith('/index.html')
    assert asyncio.run(uvicorn_page_capture('/page?tab=2')).endswith('/page.html')


def test_uvicorn_page_capture_propagates_http_error(tmp_path, monkeypatch):
    """The panel answered 500 — capture throws, and does not write an error file as a page."""
    _client_for(monkeypatch, _Resp('<h1>Internal</h1>', 500))
    out = tmp_path / 'never.html'
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(uvicorn_page_capture('/broken', out=str(out)))
    assert not out.exists()


def test_uvicorn_page_capture_closes_client(tmp_path, monkeypatch):
    """The client is closed either way: the connection pool does not leak on every capture."""
    made = _client_for(monkeypatch, _Resp('<p>ok</p>'))
    asyncio.run(uvicorn_page_capture('/p', out=str(tmp_path / 'p.html')))
    assert made[0].closed


# ————— serves: a marker in what is served —————

def test_uvicorn_page_serves_names_line_of_marker(monkeypatch):
    """The edit arrived — the line number and the line itself are named, not just a "yes"."""
    text = '<html>\n<div class="a">\n<div class="new-grid">\n</html>'
    _client_for(monkeypatch, _Resp(text))
    got = asyncio.run(uvicorn_page_serves('new-grid', '/admin/p'))
    assert got == {'found': True, 'path': '/admin/p', 'line': 3,
                   'text': '<div class="new-grid">'}


def test_uvicorn_page_serves_reports_absence(monkeypatch):
    """There is no marker — found is False, no line; this is "the edit did not arrive", not an error."""
    _client_for(monkeypatch, _Resp('<html>\n<div class="old">\n</html>'))
    got = asyncio.run(uvicorn_page_serves('new-grid', '/admin/p'))
    assert got == {'found': False, 'path': '/admin/p', 'line': None, 'text': ''}


def test_uvicorn_page_serves_truncates_long_line(monkeypatch):
    """A line is sliced to 160 characters: the whole HTML of a minified page does not fit into an argument."""
    _client_for(monkeypatch, _Resp('<div>' + 'x' * 300 + 'MARK' + 'y' * 300 + '</div>'))
    got = asyncio.run(uvicorn_page_serves('MARK', '/min'))
    assert got['found'] and got['line'] == 1 and len(got['text']) == 160


def test_uvicorn_page_serves_strips_line(monkeypatch):
    """The template's indent is not dragged into the human line: the line from the output is trimmed at the edges."""
    _client_for(monkeypatch, _Resp('   \t  MARK   \n'))
    got = asyncio.run(uvicorn_page_serves('MARK', '/p'))
    assert got['text'] == 'MARK'


class _Resp:
    def __init__(self, text='', status_code=200):
        self.text = text
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(f'{self.status_code}', request=None, response=None)


class _Client:
    def __init__(self, resp):
        self.base_url = ORIGIN + '/'
        self.resp = resp
        self.closed = False
        self.calls = []

    async def request(self, method, path, **kw):
        self.calls.append((method, path, kw))
        return self.resp

    async def aclose(self):
        self.closed = True


def _client_for(monkeypatch, resp):
    made = []
    async def fake_client(base=''):
        client = _Client(resp)
        made.append(client)
        return client
    monkeypatch.setattr(page_mod, 'uvicorn_panel_client', fake_client)
    return made
