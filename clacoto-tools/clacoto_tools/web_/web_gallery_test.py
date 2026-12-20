"""Tests of the `web_gallery` gallery: squeezing the suffixes and the summary — offline, HTTP a doll.

`httpx.AsyncClient` is substituted in the httpx module itself: `web_gallery` imports it
inside the functions, there is no addressable name in the module.
"""
import asyncio
import json

import httpx
import pytest

from clacoto_tools.web_ import web_gallery


# ————— squeezing the suffix —————

@pytest.mark.parametrize('thumb,base', [
    ('https://x/a-s.jpg', 'a.jpg'),
    ('https://x/a-thumb.png', 'a.png'),
    ('https://x/a-200x200.jpg', 'a.jpg'),
    ('https://x/a_small.webp', 'a.webp'),
    ('https://x/a@2x.jpg', 'a.jpg'),
])
def test_original_strips_thumb_suffix_and_flags_guess(thumb, base):
    """The original is the name without the suffix; if squeezed — the original is guessed (fallback not empty)."""
    orig, guess = web_gallery._original(thumb)
    assert orig.endswith('/' + base)
    assert guess == (thumb if base != thumb.rsplit('/', 1)[-1] else '')


def test_original_without_suffix_is_not_a_guess():
    """No suffix — the link is the real original, there is nothing to guess."""
    assert web_gallery._original('https://x/a.jpg') == ('https://x/a.jpg', '')


def test_original_url_without_file_extension_survives():
    """A file without an extension is no reason to drop the parsing of the whole page."""
    orig, guess = web_gallery._original('https://x/v1.2/photo')
    assert orig == 'https://x/v1.2/photo'


def test_gallery_prefers_dumped_original_over_guess(monkeypatch):
    """A thumbnail + the original in one tag: a.jpg gets into the list, no guess."""
    rows = _gallery(monkeypatch,
                    '<img src="/img/a-s.jpg" data-src="/img/a.jpg">')
    assert rows == [{'url': 'https://site.example/img/a.jpg', 'fallback': ''}]


def test_gallery_only_guess_keeps_fallback(monkeypatch):
    """In the dump there is only a thumbnail — the original is guessed, fallback must stay."""
    rows = _gallery(monkeypatch, '<img src="/img/b-thumb.jpg">')
    assert rows == [{'url': 'https://site.example/img/b.jpg',
                     'fallback': 'https://site.example/img/b-thumb.jpg'}]


def test_gallery_srcset_variants_merge_and_query_dropped(monkeypatch):
    """srcset with descriptors and `?v=`: variants of one photo — one row, the guess first."""
    rows = _gallery(monkeypatch,
                    '<img srcset="/img/c-200x200.jpg 200w, /img/c-s.jpg 1w" '
                    'src="/img/c.png?v=3">')
    urls = sorted(r['url'] for r in rows)
    assert urls == ['https://site.example/img/c.jpg',
                    'https://site.example/img/c.png']
    c = [r for r in rows if r['url'].endswith('c.jpg')][0]
    assert c['fallback'] == 'https://site.example/img/c-200x200.jpg'


def test_gallery_skips_service_graphics(monkeypatch):
    """svg/ico are utility graphics, they do not go into the photos; a tag without pictures — empty."""
    rows = _gallery(monkeypatch,
                    '<img src="/logo.svg"><img src="/fav.ico"><p>text</p>')
    assert rows == []


# ————— the download —————

def test_download_falls_back_on_404_and_writes_manifest(monkeypatch, tmp_path):
    """The guessed original 404s — we download the fallback, the file name — the original, the registry appended."""
    items = [{'url': 'https://site.example/img/x.jpg',
              'fallback': 'https://site.example/img/x-s.jpg'}]
    routes = {'https://site.example/img/x.jpg': _Resp(404),
              'https://site.example/img/x-s.jpg': _Resp(200, content=b'JPEGDATA')}
    monkeypatch.setattr(httpx, 'AsyncClient', _client(routes))

    rows = asyncio.run(web_gallery.web_gallery_download(items, str(tmp_path)))

    assert rows == [{'file': 'x.jpg', 'url': 'https://site.example/img/x-s.jpg'}]
    assert (tmp_path / 'x.jpg').read_bytes() == b'JPEGDATA'
    manifest = json.loads((tmp_path / 'gallery.json').read_text())
    assert manifest[0]['file'] == 'x.jpg'


def test_download_skips_already_fetched_files(monkeypatch, tmp_path):
    """The file by this name is already downloaded — no repeated request, the registry not bloated."""
    (tmp_path / 'y.jpg').write_bytes(b'old')
    (tmp_path / 'gallery.json').write_text(
        json.dumps([{'file': 'y.jpg', 'url': 'u'}]))
    calls = []

    class Client:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            calls.append(url)
            return _Resp(200, content=b'new')
    monkeypatch.setattr(httpx, 'AsyncClient', Client)
    rows = asyncio.run(web_gallery.web_gallery_download(
        [{'url': 'https://site.example/y.jpg', 'fallback': ''}], str(tmp_path)))
    assert rows == [] and calls == []
    assert (tmp_path / 'y.jpg').read_bytes() == b'old'


def test_download_reports_error_when_both_variants_dead(monkeypatch, tmp_path):
    """Neither the original nor the fallback — a row {'err': name}, the file not created."""
    routes = {u: _Resp(404) for u in
              ('https://site.example/z.jpg', 'https://site.example/z-s.jpg')}
    monkeypatch.setattr(httpx, 'AsyncClient', _client(routes))
    rows = asyncio.run(web_gallery.web_gallery_download(
        [{'url': 'https://site.example/z.jpg',
          'fallback': 'https://site.example/z-s.jpg'}], str(tmp_path)))
    assert rows == [{'err': 'z.jpg'}]
    assert not (tmp_path / 'z.jpg').exists()


class _Resp:
    def __init__(self, status=200, text='', content=b''):
        self.status_code = status
        self.text = text
        self.content = content

    def raise_for_status(self):
        if self.status_code != 200:
            raise RuntimeError(f'HTTP {self.status_code}')


def _client(routes):
    def factory(**kw):
        class C:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url):
                return routes[url]
        return C()
    return factory


# ————— selection from the HTML —————

def _gallery(monkeypatch, html, url='https://site.example/g/page'):
    monkeypatch.setattr(httpx, 'AsyncClient', _client({url: _Resp(200, html)}))
    return asyncio.run(web_gallery.web_gallery(url))
