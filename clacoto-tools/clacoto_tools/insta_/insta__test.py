"""Tests for `insta_`: profile card parsing from the dump, counters behind the wall, look and download — offline.

No network: the page comes through `_page`, and the two web_insta calls through
monkeypatch. Real module decisions are checked: which fields come from the dump,
the window around the counters, defaults at a login wall, media slicing by
`limit`, and the crawler URL building in `_page`.
"""
import asyncio
import json
import pytest
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx

import clacoto_tools.insta_.insta_ as insta_mod
import clacoto_tools.web_.web_insta as web_insta_mod
from clacoto_tools.web_.web_insta import WEB_INSTA_UA

INSTA_FILE = str(Path(insta_mod.__file__).resolve())


# ————— the profile card —————

def test_profile_reads_card_fields_from_dump(monkeypatch):
    """All card fields from the polaris dump: name, bio, counters as numbers, privacy."""
    monkeypatch.setattr(insta_mod, '_page', _stub_page(_dump_html(following=377)))
    card = asyncio.run(insta_mod.insta_profile('https://www.instagram.com/nasa/'))
    assert card == {'username': 'nasa', 'full_name': 'NASA', 'biography': 'Space',
                    'follower_count': 83_000_000, 'following_count': 377,
                    'is_private': False, 'pk': '1234567890'}


def test_profile_unescapes_full_name_and_biography(monkeypatch):
    """Dump escapes (`\u2014`, `\n`, `\"`) reach the card decoded, not as slashes."""
    html = ('{"username":"nasa","full_name":"NASA \\u0026 Space\\\"X","biography":"Sticks \\u2014 '
            'launches\\nand landings","follower_count":42,"following_count":7,'
            '"is_private":false,"pk":"777000111"}')
    monkeypatch.setattr(insta_mod, '_page', _stub_page(html))
    card = asyncio.run(insta_mod.insta_profile('nasa'))
    assert card['full_name'] == 'NASA & Space"X'
    assert card['biography'] == 'Sticks — launches\nand landings'


def test_profile_ignores_usernames_far_from_counters(monkeypatch):
    """A ±3000 window around follower_count: the first post's username cannot swap the card."""
    decoy = '"username":"early_author","full_name":"First Post Author",'
    html = decoy + 'x' * 4200 + _dump_html()
    monkeypatch.setattr(insta_mod, '_page', _stub_page(html))
    card = asyncio.run(insta_mod.insta_profile('nasa'))
    assert card['username'] == 'nasa' and card['full_name'] == 'NASA'
    assert 'early_author' not in card.values()


def test_profile_without_counters_falls_back_to_whole_page(monkeypatch):
    """No counters in the dump — the window is the whole page: username and is_private still found."""
    html = '"pk":"555000111","username":"nasa","full_name":"NASA","is_private":true'
    monkeypatch.setattr(insta_mod, '_page', _stub_page(html))
    card = asyncio.run(insta_mod.insta_profile('nasa'))
    assert card['username'] == 'nasa'
    assert card['is_private'] is True
    assert card['follower_count'] == 0 and card['following_count'] == 0


def test_profile_login_wall_gives_empty_card(monkeypatch):
    """A stub page without the dump: empty strings and zeros, not invention and no KeyError."""
    html = '<html><title>Login • Instagram</title><body>Log in to see photos</body></html>'
    monkeypatch.setattr(insta_mod, '_page', _stub_page(html))
    card = asyncio.run(insta_mod.insta_profile('nasa'))
    assert card == {'username': '', 'full_name': '', 'biography': '', 'follower_count': 0,
                    'following_count': 0, 'is_private': False, 'pk': ''}


def test_profile_is_private_only_true_is_true(monkeypatch):
    """`is_private` is a bool flag from the dump string: `false` must read as False, not as a non-empty string."""
    monkeypatch.setattr(insta_mod, '_page', _stub_page(_dump_html(private=True)))
    assert asyncio.run(insta_mod.insta_profile('nasa'))['is_private'] is True


# ————— counters behind the wall —————

def test_followers_returns_count_not_list(monkeypatch):
    """Anonymous followers — a number only: `users` empty, `wall` raised, username from the card."""
    monkeypatch.setattr(insta_mod, '_page', _stub_page(_dump_html()))
    res = asyncio.run(insta_mod.insta_followers('nasa'))
    assert res == {'username': 'nasa', 'count': 83_000_000, 'users': [], 'wall': True}


def test_following_returns_count_not_list(monkeypatch):
    """The profile's following — the same wall: the following_count counter, no names."""
    monkeypatch.setattr(insta_mod, '_page', _stub_page(_dump_html(following=377)))
    res = asyncio.run(insta_mod.insta_following('nasa'))
    assert res == {'username': 'nasa', 'count': 377, 'users': [], 'wall': True}


# ————— look and download —————

def test_look_reports_total_and_trims_media_by_limit(monkeypatch):
    """`insta_look`: total covers the whole list, `limit` cuts only the carried part; limit=0 — all."""
    media = [{'pk': str(i), 'taken_at': i, 'url': f'u{i}', 'w': 1, 'h': 1} for i in range(5)]
    monkeypatch.setattr(insta_mod, '_page', _stub_page(_dump_html()))
    monkeypatch.setattr(insta_mod, 'web_insta_posts', _stub_posts(media))
    trimmed = asyncio.run(insta_mod.insta_look('nasa', limit=2))
    assert trimmed['media_total'] == 5 and trimmed['media'] == media[:2]
    assert trimmed['profile']['username'] == 'nasa'
    whole = asyncio.run(insta_mod.insta_look('nasa'))
    assert whole['media'] == media and whole['media_total'] == 5


def test_pull_downloads_sliced_media_into_out(monkeypatch):
    """`insta_pull`: the download gets the `limit`-sliced list; the directory and return match web_insta."""
    media = [{'pk': str(i), 'taken_at': i, 'url': f'u{i}', 'w': 1, 'h': 1} for i in range(3)]
    seen = {}
    monkeypatch.setattr(insta_mod, 'web_insta_posts', _stub_posts(media))
    monkeypatch.setattr(insta_mod, 'web_insta_download', _stub_download(seen))
    got = asyncio.run(insta_mod.insta_pull('nasa', '/tmp/dest', limit=2))
    assert seen['media'] == media[:2] and seen['out'] == '/tmp/dest'
    assert got == [{'file': 'a.jpg', 'pk': '1'}]
    asyncio.run(insta_mod.insta_pull('nasa', '/tmp/dest'))
    assert seen['media'] == media   # limit=0 — nothing was cut


def test_look_and_pull_forward_proxy_to_media_and_download(monkeypatch):
    """The proxy reaches the media fetch and the download, not only the card page."""
    calls = {}
    media = [{'pk': '1', 'taken_at': 1, 'url': 'u1', 'w': 1, 'h': 1}]

    async def posts(url, proxy=''):
        calls['posts'] = (url, proxy)
        return list(media)

    async def download(media, out, concurrency=6, proxy=''):
        calls['download'] = (out, proxy)
        return []
    monkeypatch.setattr(insta_mod, '_page', _stub_page(_dump_html()))
    monkeypatch.setattr(insta_mod, 'web_insta_posts', posts)
    monkeypatch.setattr(insta_mod, 'web_insta_download', download)
    asyncio.run(insta_mod.insta_look('nasa', proxy='http://proxy:1', limit=1))
    assert calls['posts'] == ('nasa', 'http://proxy:1')
    asyncio.run(insta_mod.insta_pull('nasa', '/tmp/dest', proxy='http://proxy:1', limit=1))
    assert calls['posts'] == ('nasa', 'http://proxy:1')
    assert calls['download'] == ('/tmp/dest', 'http://proxy:1')


# ————— the page through crawler eyes —————

def test_page_builds_crawler_url_and_ua_for_bare_username(monkeypatch):
    """`@name` becomes a profile URL, the request goes as Googlebot, no proxy — proxy=None."""
    fake, calls = _fake_httpx(_dump_html())
    monkeypatch.setitem(sys.modules, 'httpx', fake)
    html = asyncio.run(insta_mod._page('nasa/', ''))
    assert html == _dump_html()
    assert calls[0][1]['headers']['User-Agent'] == WEB_INSTA_UA
    assert calls[0][1]['proxy'] is None
    assert calls[1][1] == 'https://www.instagram.com/nasa/'


def test_page_keeps_full_url_and_forwards_proxy(monkeypatch):
    """A full link is not rewritten; the socks proxy reaches the client."""
    fake, calls = _fake_httpx('<html/>')
    monkeypatch.setitem(sys.modules, 'httpx', fake)
    asyncio.run(insta_mod._page('https://www.instagram.com/nasa/', proxy='socks5://127.0.0.1:1080'))
    assert calls[1][1] == 'https://www.instagram.com/nasa/'
    assert calls[0][1]['proxy'] == 'socks5://127.0.0.1:1080'


def test_page_raises_on_http_error(monkeypatch):
    """404/6xx from Instagram raises HTTPStatusError outward, not stub text."""
    fake, _ = _fake_httpx('<html/>', status=404)
    monkeypatch.setitem(sys.modules, 'httpx', fake)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(insta_mod._page('nasa', ''))


def test_profile_propagates_http_error(monkeypatch):
    """An HTTP wall does not turn into an empty card: the caller sees the error."""
    fake, _ = _fake_httpx('<html/>', status=429)
    monkeypatch.setitem(sys.modules, 'httpx', fake)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(insta_mod.insta_profile('nasa'))


# ————— CLI —————

def test_cli_profile_prints_card_json(monkeypatch, capsys):
    """`--what profile` — the whole card to stdout as one JSON, without fetching media."""
    fake, _ = _fake_httpx(_dump_html())
    monkeypatch.setitem(sys.modules, 'httpx', fake)
    monkeypatch.setattr(sys, 'argv', ['insta_', 'nasa', '--what', 'profile'])
    runpy.run_path(INSTA_FILE, run_name='__main__')
    card = json.loads(capsys.readouterr().out)
    assert card['username'] == 'nasa' and card['follower_count'] == 83_000_000


def test_cli_followers_prints_wall_count(monkeypatch, capsys):
    """`--what followers` — the counter with the wall, the same contract as the function."""
    fake, _ = _fake_httpx(_dump_html())
    monkeypatch.setitem(sys.modules, 'httpx', fake)
    monkeypatch.setattr(sys, 'argv', ['insta_', 'nasa', '--what', 'followers'])
    runpy.run_path(INSTA_FILE, run_name='__main__')
    res = json.loads(capsys.readouterr().out)
    assert res == {'username': 'nasa', 'count': 83_000_000, 'users': [], 'wall': True}


def test_cli_out_reports_downloaded_and_errors(monkeypatch, capsys, tmp_path):
    """`--out … --limit 2` — halved by the cut: the tally counts good and failing manifest rows."""
    media = [{'pk': str(i), 'taken_at': i, 'url': f'u{i}', 'w': 1, 'h': 1} for i in range(3)]
    seen = {}
    monkeypatch.setattr(web_insta_mod, 'web_insta_posts', _stub_posts(media))
    monkeypatch.setattr(web_insta_mod, 'web_insta_download',
                        _stub_download(seen, extra_err=True))
    monkeypatch.setattr(sys, 'argv', ['insta_', 'nasa', '--out', str(tmp_path), '--limit', '2'])
    runpy.run_path(INSTA_FILE, run_name='__main__')
    out = capsys.readouterr().out
    assert 'downloaded: 1, errors: 1' in out
    assert seen['media'] == media[:2] and seen['out'] == str(tmp_path)


# ————— stand-ins —————

def _dump_html(username='nasa', full_name='NASA', biography='Space', followers=83_000_000,
               following=0, private=False, pk='1234567890'):
    """A slice of the profile-page polaris dump: card fields next to follower_count."""
    return ('{"props":{"x":['
            f'"pk":"{pk}","username":"{username}","full_name":"{full_name}",'
            f'"biography":"{biography}",'
            f'"follower_count":{followers},"following_count":{following},'
            f'"is_private":{"true" if private else "false"}'
            ']}}')


def _stub_page(html):
    """A fake page instead of `_page`: the dump is served without network, url ignored."""
    async def page(url, proxy=''):
        return html
    return page


def _stub_posts(media):
    """A `web_insta_posts` fake: the same media list for any profile."""
    async def posts(url, proxy=''):
        return list(media)
    return posts


def _stub_download(seen, extra_err=False):
    """A `web_insta_download` fake: remembers what and where was downloaded; no network or disk."""
    async def download(media, out, concurrency=6, proxy=''):
        seen['media'], seen['out'] = media, out
        rows = [{'file': 'a.jpg', 'pk': '1'}]
        if extra_err:
            rows.append({'err': 'HTTP 403', 'pk': '2'})
        return rows
    return download


def _fake_httpx(text='', status=200):
    """A fake httpx module: one page for any request, all traffic lands in the calls list."""
    calls = []

    class _Resp:
        def __init__(self, url):
            self.url, self.text, self.status_code = url, text, status

        def raise_for_status(self):
            if self.status_code >= 400:
                req = httpx.Request('GET', self.url)
                raise httpx.HTTPStatusError('wall', request=req,
                                            response=httpx.Response(self.status_code, request=req))

    class _Client:
        def __init__(self, timeout=None, follow_redirects=None, proxy=None, headers=None):
            calls.append(('init', {'proxy': proxy, 'headers': headers}))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url):
            calls.append(('get', url))
            return _Resp(url)

    return SimpleNamespace(AsyncClient=_Client), calls
