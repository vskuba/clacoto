"""Tests for `osint_wiki` — offline: the REST extract and the action API on a fake httpx.

Checked are introducing yourself to the foundation (UA), title encoding in the
REST url, action-API parameter building (`exintro` only for the intro), pages
parsing, and HTTP/network errors.
"""
import httpx

import clacoto_tools.osint_.osint_wiki as wiki
from clacoto_tools.osint_.osint_wiki import osint_wiki_summary, osint_wiki_text

SUMMARY_JS = {
    'title': 'Ariete',
    'extract': 'Ariete is an Italian home appliance brand.',
    'content_urls': {'desktop': {'page': 'https://it.wikipedia.org/wiki/Ariete'}},
}


# ————— the REST extract —————

def test_summary_title_quoted_and_introduced(monkeypatch):
    """Spaces -> `_`, brackets stay; the foundation sees a non-scripty UA; fields parsed."""
    get = _get(_Resp(SUMMARY_JS))
    _patch_summary(monkeypatch, get)
    res = osint_wiki_summary('it', 'Ariete (company)')
    assert get.calls[0]['url'] == ('https://it.wikipedia.org/api/rest_v1/page/summary'
                                   '/Ariete_(company)')
    assert get.calls[0]['headers'] is wiki.OSINT_WIKI_UA
    assert 'Mozilla' not in get.calls[0]['headers']['User-Agent']
    assert res == {'ok': True, 'title': 'Ariete',
                   'extract': 'Ariete is an Italian home appliance brand.',
                   'url': 'https://it.wikipedia.org/wiki/Ariete', 'error': ''}


def test_summary_without_content_urls_gives_empty_link(monkeypatch):
    """No content_urls key — an empty link, not a crash."""
    _patch_summary(monkeypatch, _get(_Resp({'title': 'X', 'extract': 'e'})))
    assert osint_wiki_summary('ru', 'X')['url'] == ''


def test_summary_200_without_extract_is_not_ok(monkeypatch):
    """200 without `extract` (a disambiguation page) — ok=False, no error."""
    _patch_summary(monkeypatch, _get(_Resp({'title': 'Ariete (chiarimenti)'})))
    res = osint_wiki_summary('it', 'Ariete')
    assert not res['ok'] and res['error'] == ''


def test_summary_reports_http_and_network_error(monkeypatch):
    """A foundation 403 — `HTTP 403`, ok=False; a network failure — the class name."""
    _patch_summary(monkeypatch, _get(_Resp({'message': 'denied'}, status=403)))
    res = osint_wiki_summary('it', 'Ariete')
    assert not res['ok'] and res['error'] == 'HTTP 403'

    _patch_summary(monkeypatch, _get(httpx.ConnectError('unreachable')))
    res = osint_wiki_summary('it', 'Ariete')
    assert not res['ok'] and res['error'] == 'ConnectError'


# ————— the page text —————

def test_text_intro_flag_drives_exintro(monkeypatch):
    """`intro=True` sends `exintro`, `intro=False` does not; redirects/explaintext are there."""
    pages = {'1': {'title': 'Ariete', 'extract': 'the intro'}}
    get = _get(_Resp({'query': {'pages': pages}}))
    _patch_text(monkeypatch, get)
    res = osint_wiki_text('ru', 'Ariete')
    params = get.calls[0]['params']
    assert params['exintro'] == '1' and params['redirects'] == '1'
    assert params['titles'] == 'Ariete' and params['explaintext'] == '1'
    assert res == {'ok': True, 'title': 'Ariete', 'text': 'the intro', 'error': ''}

    get2 = _get(_Resp({'query': {'pages': pages}}))
    _patch_text(monkeypatch, get2)
    osint_wiki_text('ru', 'Ariete', intro=False)
    assert 'exintro' not in get2.calls[0]['params']


def test_text_skips_empty_pages_and_reports_none(monkeypatch):
    """A page without extract is skipped; empty pages give "empty extract"."""
    pages = {'-1': {'missing': ''}, '7': {'title': 'Ariete', 'extract': 'the full text'}}
    _patch_text(monkeypatch, _get(_Resp({'query': {'pages': pages}})))
    res = osint_wiki_text('ru', 'Ariete', intro=False)
    assert res == {'ok': True, 'title': 'Ariete', 'text': 'the full text', 'error': ''}

    _patch_text(monkeypatch, _get(_Resp({'query': {'pages': {}}})))
    res = osint_wiki_text('ru', 'No Such')
    assert not res['ok'] and res['text'] == '' and res['error'] == 'empty extract'


def test_text_network_error_reports_class(monkeypatch):
    _patch_text(monkeypatch, _get(httpx.ReadTimeout('slow')))
    res = osint_wiki_text('ru', 'X')
    assert not res['ok'] and res['error'] == 'ReadTimeout'


# ————— stand-ins —————


class _Resp:
    def __init__(self, js, status=200):
        self._js, self.status_code = js, status

    def json(self):
        return self._js


def _get(*replies):
    calls, seq = [], list(replies)

    def fake(url, params=None, headers=None, follow_redirects=False, timeout=None, **_):
        calls.append({'url': url, 'params': params or {}, 'headers': headers or {}})
        item = seq.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    fake.calls = calls
    return fake


def _patch_summary(monkeypatch, get):
    monkeypatch.setattr(wiki.httpx, 'get', get)


def _patch_text(monkeypatch, get):
    monkeypatch.setattr(wiki.httpx, 'get', get)
