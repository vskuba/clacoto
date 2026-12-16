"""Tests of Drive bytes: thumbnail address, original, redirect refusal — offline, with faked HTTP.

No network: `google_drive_token` and `http_pool_client` are replaced. The module's decisions
are checked — which address to take for the thumbnail, that the original is called through
`alt=media`, and that `302` is a login page, not a picture.
"""
import asyncio
from contextlib import asynccontextmanager

import clacoto.google_drive_.google_drive_bytes as gb
from clacoto.google_drive_.google_drive_ import GOOGLE_DRIVE_API
from clacoto.google_drive_.google_drive_bytes import (GOOGLE_DRIVE_THUMB_BY_ID,
                                              GOOGLE_DRIVE_THUMB_SIZES, _thumb_url)


# ————— the thumbnail address —————


def test_thumb_url_replaces_suffix_not_appends():
    """An entry with `=s220` asked for 400 — the suffix is replaced, not appended as a second."""
    url = _thumb_url({'thumbnailLink': 'https://lh3.googleusercontent.com/x/KEY=s220'}, 400)
    assert url == 'https://lh3.googleusercontent.com/x/KEY=s400'
    assert '=s220=s400' not in url


def test_thumb_url_link_without_suffix_gets_one():
    """A link without a suffix — the wanted thumbnail size is appended as a single `=s`."""
    assert _thumb_url({'thumbnailLink': 'https://lh3.googleusercontent.com/x/KEY'}, 800) == \
        'https://lh3.googleusercontent.com/x/KEY=s800'


def test_thumb_url_from_record_without_link_falls_to_id():
    """An entry without `thumbnailLink` (freshly uploaded) — the address from the id alone."""
    assert _thumb_url({'id': 'AbC-123_x'}, 200) == \
        GOOGLE_DRIVE_THUMB_BY_ID.format(file_id='AbC-123_x', size=200)


def test_thumb_url_from_plain_id():
    """An id string instead of an entry — the same address by id, no extra fields needed."""
    assert _thumb_url('AbC-123_x', 1600) == \
        f'https://lh3.googleusercontent.com/d/AbC-123_x=s1600'


# ————— widths —————


def test_width_not_from_set_rejected_before_any_request(monkeypatch):
    """A width outside the set — refused before the token and the network: traffic is not burned in vain."""
    asked = []
    monkeypatch.setattr(gb, 'google_drive_token',
                        lambda *a, **kw: asked.append(1) or _token_coro())
    calls = _http(monkeypatch, _Resp())
    del calls[:]                       # the count is for requests, the client must not twitch
    try:
        _run({'id': 'x'}, width=300)
        raise AssertionError('RuntimeError expected')
    except RuntimeError as err:
        assert 'not in the set' in str(err) and '300' in str(err)
    assert not asked and not [c for c in calls if 'url' in c]


def test_allowed_sizes_all_accepted(monkeypatch):
    """Every size from `GOOGLE_DRIVE_THUMB_SIZES` passes and lands in the address."""
    for size in GOOGLE_DRIVE_THUMB_SIZES:
        calls = _http(monkeypatch, _Resp(200, content=b'px'))
        _run('FILEID', width=size)
        assert [c for c in calls if 'url' in c][-1]['url'].endswith(f'=s{size}')


# ————— the request and the answer —————


def test_preview_fetches_thumb_url_with_auth(monkeypatch):
    """Thumbnail: address with suffix, token in the header, redirects are not silently followed."""
    calls = _http(monkeypatch, _Resp(200, content=b'PNG', content_type='image/png'))
    raw, kind = _run({'id': 'FILEID', 'thumbnailLink': 'https://lh3/x/KEY=s220'}, width=400)
    assert (raw, kind) == (b'PNG', 'image/png')
    req = [c for c in calls if 'url' in c][0]
    assert req['url'] == 'https://lh3/x/KEY=s400'
    assert req['headers']['Authorization'] == 'Bearer TOK'
    assert [c for c in calls if 'client_kw' in c][0]['client_kw']['follow_redirects'] is False


def test_original_goes_through_files_alt_media(monkeypatch):
    """The original — `files/<id>?alt=media`, not a thumbnail: width 0 means full size."""
    calls = _http(monkeypatch, _Resp(200, content=b'JPEG' * 10, content_type='image/jpeg'))
    raw, kind = _run({'id': 'FILEID'})
    req = [c for c in calls if 'url' in c][0]
    assert req['url'] == f'{GOOGLE_DRIVE_API}/files/FILEID'
    assert req['params']['alt'] == 'media'
    assert req['params']['supportsAllDrives'] == 'true'
    assert (raw, kind) == (b'JPEG' * 10, 'image/jpeg')


def test_original_from_plain_string_id(monkeypatch):
    """A string instead of a Drive entry — the same original by id."""
    calls = _http(monkeypatch, _Resp(200, content=b'X'))
    _run('FILEID')
    assert [c for c in calls if 'url' in c][0]['url'].endswith('/files/FILEID')


def test_redirect_is_login_refusal_not_content(monkeypatch):
    """`302` — a login page instead of bytes: name the refusal, do not save HTML as a picture."""
    _http(monkeypatch, _Resp(302, content=b'<html>login</html>'))
    try:
        _run('FILEID', width=400)
        raise AssertionError('RuntimeError expected')
    except RuntimeError as err:
        assert 'redirected to login' in str(err)


def test_error_status_named_with_code(monkeypatch):
    """Non-200 without a redirect — the code and answer tail in the refusal text."""
    _http(monkeypatch, _Resp(403, text='permission denied'))
    try:
        _run('FILEID')
        raise AssertionError('RuntimeError expected')
    except RuntimeError as err:
        assert '403' in str(err) and 'permission denied' in str(err)


def test_missing_content_type_yields_empty_kind(monkeypatch):
    """No header — the type is an empty string, not a `KeyError`."""
    _http(monkeypatch, _Resp(200, content=b'X', content_type=''))
    assert _run('FILEID', width=200) == (b'X', '')


def test_bytes_wait_runs_coroutine(monkeypatch):
    """The synchronous entrance — the same as the asynchronous one (for CLI and scripts)."""
    _http(monkeypatch, _Resp(200, content=b'W', content_type='image/webp'))
    assert gb.google_drive_bytes_wait('FILEID', width=200) == (b'W', 'image/webp')


# ————— stand-ins —————


class _Resp:
    def __init__(self, status=200, content=b'', content_type='image/png', text=''):
        self.status_code = status
        self.content = content
        self.text = text
        self.headers = {'Content-Type': content_type} if content_type else {}


def _http(monkeypatch, response, calls=None):
    """The module's `http_pool_client` is replaced: the single GET returns `response`, all is logged to `calls`."""
    calls = calls if calls is not None else []

    class _Client:
        async def get(self, url, params=None, headers=None, **kw):
            calls.append({'url': url, 'params': params, 'headers': headers, 'kw': kw})
            return response

    @asynccontextmanager
    async def fake_client(**kw):
        calls.append({'client_kw': kw})
        yield _Client()

    monkeypatch.setattr(gb, 'http_pool_client', fake_client)
    monkeypatch.setattr(gb, 'google_drive_token',
                        lambda *a, **kw: _token_coro())
    return calls


async def _token_coro():
    return 'TOK'


def _run(file, width=0):
    return asyncio.run(gb.google_drive_bytes(file, width))
