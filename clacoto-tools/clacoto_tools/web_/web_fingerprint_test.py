"""Tests of the site fingerprint `web_fingerprint`: the marker map and the version — offline.

httpx.AsyncClient is swapped for a doll: the probes come from a "path → answer" dict,
there is no network. The parsing is checked: the stack by markers, the OpenCart version
fork, the leaks stack, the word "failure" on a fallen probe.
"""
import asyncio

import pytest

from clacoto.web_ import web_fingerprint


class _Resp:
    def __init__(self, status=200, text='', headers=None):
        self.status_code = status
        self.text = text
        self.headers = headers or {}


def _client(routes, record=None, raises=None):
    """A fake AsyncClient: the answer by path from `routes`; a path in `raises` — an exception."""
    def factory(**kw):
        class C:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, headers=None):
                path = url.split('site.example', 1)[-1] or '/'
                if record is not None:
                    record.append((url, (headers or {}).get('User-Agent')))
                if raises and path in raises:
                    raise raises[path]
                return routes[path]
        return C()
    return factory


def _run(url='https://site.example', **kw):
    return asyncio.run(web_fingerprint.web_fingerprint(url, **kw))


def test_wordpress_markers_build_stack_and_leaks(monkeypatch):
    """wp-json in the body and wp-content in robots: a WordPress stack, leaks — not the main page."""
    routes = {'/': _Resp(200, 'see /wp-json/ for api'),
              '/admin/': _Resp(404, ''),
              '/robots.txt': _Resp(200, 'wp-content/themes/x')}
    monkeypatch.setattr(web_fingerprint.httpx, 'AsyncClient', _client(routes))
    res = _run()
    assert res['engine'] == 'WordPress'
    assert res['entries'] == {'/': 200, '/admin/': res['entries']['/admin/'],
                              '/robots.txt': 200}
    assert res['leaks'] == ['/robots.txt']          # the main page is not a leak
    assert {e['marker'] for e in res['evidence']} == {'wp-json', 'wp-content'}


def test_marker_from_cookie_counts_and_ua_sent(monkeypatch):
    """An OCSESSID cookie in the header — a marker just as strong as in the body; we send a browser UA."""
    seen = []
    routes = {'/': _Resp(200, '', {'Set-Cookie': 'OCSESSID=abc'}),
              '/admin/': _Resp(404, ''), '/robots.txt': _Resp(404, '')}
    monkeypatch.setattr(web_fingerprint.httpx, 'AsyncClient',
                        _client(routes, record=seen))
    res = _run()
    assert res['engine'] == 'OpenCart'
    assert 'OpenCart session cookie' in [e['why'] for e in res['evidence']]
    assert [u for u, _ in seen] and all(ua == 'Mozilla/5.0' for _, ua in seen)


def test_opencart_version_split_by_storage_probe(monkeypatch):
    """The OpenCart version: without a /system/storage/ probe — 2.0–2.2, with a live one — 2.3+/3."""
    routes = {'/': _Resp(200, 'index.php?route=common/home'),
              '/system/storage/': _Resp(404, '')}
    monkeypatch.setattr(web_fingerprint.httpx, 'AsyncClient', _client(routes))
    res = _run(probes=('/', '/system/storage/'))
    assert res['version'] == '2.0–2.2 (storage not visible)'
    # now the storage probe answers — the same map gives the other branch
    routes['/system/storage/'] = _Resp(200, 'index.php?route=install')
    res = _run(probes=('/', '/system/storage/'))
    assert res['version'] == '2.3+/3'


def test_header_marker_alone_leaves_engine_unknown(monkeypatch):
    """X-Powered-By — a testimony, but not a stack: the engine stays '?'.  """
    routes = {p: _Resp(200, '', {'X-Powered-By': 'PHP/8.1'})
              for p in ('/', '/admin/', '/robots.txt')}
    monkeypatch.setattr(web_fingerprint.httpx, 'AsyncClient', _client(routes))
    res = _run()
    assert res['engine'] == '?' and res['stack'] == []
    assert res['evidence'] and res['evidence'][0]['marker'] == 'X-Powered-By'


def test_dead_probe_recorded_as_failure_not_status(monkeypatch):
    """A fallen probe — "failure: ConnectError" in entries, Leaks does not pick it up."""
    import httpx
    routes = {'/': _Resp(200, ''), '/admin/': _Resp(301, '')}
    monkeypatch.setattr(web_fingerprint.httpx, 'AsyncClient',
                        _client(routes, raises={'/robots.txt': httpx.ConnectError('x')}))
    res = _run()
    assert res['entries']['/robots.txt'] == 'failure: ConnectError'
    assert res['leaks'] == []           # a 301 is not a leak, a failure all the more


def test_url_trailing_slash_stripped_before_probing(monkeypatch):
    """A base with a trailing slash does not breed `//admin/` — the probes go with clean paths."""
    seen = []
    routes = {p: _Resp(200, '') for p in ('/', '/admin/', '/robots.txt')}
    monkeypatch.setattr(web_fingerprint.httpx, 'AsyncClient',
                        _client(routes, record=seen))
    _run(url='https://site.example/')
    assert all('//' not in u.split('site.example', 1)[-1] for u, _ in seen)
