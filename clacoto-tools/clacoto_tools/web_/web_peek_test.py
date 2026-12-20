"""Tests of `web_peek`: answer parsing and markers — the pool's client is substituted, no network.

What is checked is what is not visible from `httpx` itself: the answer's shape,
`json`/`None`, the markers' line numbers and the trimming of the exit's address without a
scheme.
"""
import asyncio

import pytest

import clacoto_tools.web_.web_peek as peek_mod
from clacoto_tools.web_.web_peek import _proxy_url, web_peek, web_peek_markers


# ————— the answer's shape —————

def test_answer_shape_is_named_in_full(monkeypatch):
    """Status, headers, length in bytes, text and the final address — one dict."""
    sink = _pool(monkeypatch, {}, _Resp(status=201, body='hello'.encode(),
                                        url='https://site.test/final'))
    out = asyncio.run(web_peek('https://site.test/x'))
    assert out['status'] == 201
    assert out['headers']['server'] == 'nginx'
    assert out['length'] == len('hello'.encode())          # bytes, not characters
    assert out['text'] == 'hello' and out['json'] is None
    assert out['url'] == 'https://site.test/final'
    assert sink['method'] == 'GET' and sink['content'] is None


def test_json_body_is_parsed_and_html_is_not(monkeypatch):
    """JSON is parsed into an object; non-JSON — None, not an exception."""
    monkeypatch.setattr(peek_mod, 'http_pool_client',
                        lambda **kw: _Client({}, _Resp(body=b'{"a": 1}')))
    assert asyncio.run(web_peek('https://site.test/api'))['json'] == {'a': 1}

    monkeypatch.setattr(peek_mod, 'http_pool_client',
                        lambda **kw: _Client({}, _Resp(body=b'<html>nope')))
    assert asyncio.run(web_peek('https://site.test/'))['json'] is None


def test_request_arguments_reach_the_client(monkeypatch):
    """The method, body and headers go to the request as they are; the assembled client — the redirect and the timeout."""
    sink = _pool(monkeypatch, {}, _Resp())
    asyncio.run(web_peek('https://site.test/x', method='POST', content='{"a":1}',
                         headers={'X-Test': '1'}, timeout=7, follow_redirects=True))
    assert sink['method'] == 'POST' and sink['content'] == '{"a":1}'
    assert sink['headers'] == {'X-Test': '1'}
    assert sink['factory']['follow_redirects'] is True and sink['factory']['timeout'] == 7


def test_proxy_without_scheme_gets_http_prefix(monkeypatch):
    """`ip:port` of proxy registries is unintelligible to httpx — we trim it to `http://...`; a scheme we do not touch."""
    sink = _pool(monkeypatch, {}, _Resp())
    asyncio.run(web_peek('https://site.test/x', proxy='203.0.113.7:3128'))
    assert sink['factory']['proxy'] == 'http://203.0.113.7:3128'
    asyncio.run(web_peek('https://site.test/x', proxy='socks5://h:1080'))
    assert sink['factory']['proxy'] == 'socks5://h:1080'
    asyncio.run(web_peek('https://site.test/x'))            # no exit — empty, not None
    assert sink['factory']['proxy'] == ''


@pytest.mark.parametrize('given, want', [
    ('h:8080', 'http://h:8080'),                      # a proxy registry without a scheme
    (' h:8080 ', 'http://h:8080'),                    # spaces from the clipboard
    ('user:pw@h:3128', 'http://user:pw@h:3128'),      # a login without a scheme — trimmed too
    ('https://h:8443', 'https://h:8443'),             # a scheme is there — untouched
])
def test_proxy_url_normalization(given, want):
    assert _proxy_url(given) == want


# ————— markers —————

def test_markers_name_line_numbers(monkeypatch):
    """Grep behavior: the line number of the first hit, an absent one — None, the status alongside."""
    async def fake_peek(url, **kw):
        return {'status': 200, 'text': 'header\n<div id="root">\nskeleton\nskeleton too'}
    monkeypatch.setattr(peek_mod, 'web_peek', fake_peek)

    out = asyncio.run(web_peek_markers('https://site.test/',
                                       ['<div id="root">', 'nothing here', 'skeleton']))
    assert out == {'status': 200, '<div id="root">': 2, 'nothing here': None, 'skeleton': 3}


class _Resp:
    """A stand-in for the httpx answer: the body as bytes, `json()` raises ValueError like the real one."""

    def __init__(self, status=200, body=b'hello', headers=None, url='https://site.test/x'):
        self.status_code, self.content, self.url = status, body, url
        self.headers = headers or {'server': 'nginx'}

    @property
    def text(self):
        return self.content.decode('utf-8')

    def json(self):
        import json
        return json.loads(self.content)


class _Client:
    """A stand-in for `http_pool_client`: instead of the network — the recorded request arguments."""

    def __init__(self, sink, resp):
        self.sink, self.resp = sink, resp

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def request(self, method, url, content=None, headers=None):
        self.sink.update({'method': method, 'url': url, 'content': content,
                          'headers': headers})
        return self.resp


def _pool(monkeypatch, sink, resp):
    """A client fake + a record of how it was assembled (timeout, proxy, redirects)."""
    def factory(**kw):
        sink.update({'factory': kw})
        return _Client(sink, resp)
    monkeypatch.setattr(peek_mod, 'http_pool_client', factory)
    return sink
