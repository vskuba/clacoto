"""Tests of the `web_grab` download: sniff by the head, the path in JSON, a refusal to a page — offline.

httpx.Client is a doll with a table of "url → body"; files are written to tmp_path, and
`file_check` works for real: the check "head vs extension" is genuine.
"""
from web_ import web_grab

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 40
JPG = b'\xff\xd8\xff' + b'1' * 40
HTML = b'<html><body>login wall</body></html>'


class _Client:
    """An httpx.Client fake: a table of answers, a request counter."""

    def __init__(self, routes, calls=None, **kw):
        self.routes, self.calls = routes, calls

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url):
        if self.calls is not None:
            self.calls.append(url)
        return type('R', (), {'content': self.routes[url]})


def _patch(monkeypatch, routes, calls=None):
    monkeypatch.setattr(web_grab.httpx, 'Client',
                        lambda **kw: _Client(routes, calls))


# ————— the pure logic —————

def test_sniff_reads_real_magic_not_extension():
    """The type by the first bytes; jpeg gives 'jpg', RIFF without WEBP is not webp."""
    assert web_grab._sniff(PNG) == 'png'
    assert web_grab._sniff(JPG) == 'jpg'
    assert web_grab._sniff(b'RIFF____WEBPVP8 ') == 'webp'
    assert web_grab._sniff(b'RIFF____AVI 00') == ''
    assert web_grab._sniff(b'{"a":1}') == 'json' and web_grab._sniff(b'  [1]') == 'json'
    assert web_grab._sniff(b'plain text') == ''


def test_cut_walks_dict_lists_and_wildcards():
    """The dotted path: an int key is a list, '*' walks both a dict and a list."""
    body = {'query': {'pages': {'777': {'imageinfo': [{'thumburl': 'http://i/1.jpg'}]}}}}
    assert web_grab._cut(body, 'query.pages.*.imageinfo.0.thumburl'.split('.')) \
        == ['http://i/1.jpg']    # after '*' the tail of the path goes over each element
    assert web_grab._cut({'a': 1, 'b': 2}, ['*']) == [1, 2]
    assert web_grab._cut({'a': {'x': [9]}}, ['a', 'x', '*']) == [9]


# ————— the download run —————

def test_grab_saves_honest_png_with_brave_ua(tmp_path, monkeypatch):
    """A picture: the file in place, type by the head, a browser UA, the extension stamped in."""
    seen_kw = {}

    def factory(**kw):
        seen_kw.update(kw)
        return _Client({'http://x/logo': PNG})
    monkeypatch.setattr(web_grab.httpx, 'Client', factory)

    [row] = web_grab.web_grab('http://x/logo', to=str(tmp_path))

    assert row['type'] == 'png' and row['why'] == ''
    assert (tmp_path / 'logo.png').read_bytes() == PNG
    assert row['file'].endswith('logo.png')
    assert seen_kw['headers']['User-Agent'].startswith('Mozilla/5.0 (X11')


def test_grab_refuses_page_instead_of_file(tmp_path, monkeypatch):
    """HTML instead of a file — a refusal in words, the disk empty: a silent .jpg is last era's hell."""
    _patch(monkeypatch, {'http://x/pic.jpg': HTML})
    [row] = web_grab.web_grab('http://x/pic.jpg', to=str(tmp_path))
    assert row['file'] == '' and row['type'] == 'html'
    assert 'page instead of a file' in row['why']
    assert list(tmp_path.iterdir()) == []


def test_grab_deletes_file_when_head_lies(tmp_path, monkeypatch):
    """They handed out junk under a .jpg — the file deleted, why from file_check, not "intact"."""
    _patch(monkeypatch, {'http://x/bad.jpg': b'not an image at all'})
    [row] = web_grab.web_grab('http://x/bad.jpg', to=str(tmp_path))
    # the why comes from `file_check` (the file_ module, other work in progress) — its word is expected as is
    assert row['file'] == '' and 'голова' in row['why']
    assert not (tmp_path / 'bad.jpg').exists()


def test_grab_expands_json_api_by_path_and_skips_the_json(tmp_path, monkeypatch):
    """A JSON answer with --path unwinds into links; the JSON itself does not ride to disk."""
    api = (b'{"query": {"pages": {"1": {"imageinfo": [{"thumburl": '
           b'"http://cdn/a.png"}]}}}}')
    calls = []
    _patch(monkeypatch, {'http://x/api': api, 'http://cdn/a.png': PNG}, calls)

    rows = web_grab.web_grab(['http://x/api'], to=str(tmp_path),
                             path='query.pages.*.imageinfo.0.thumburl')

    assert calls == ['http://x/api', 'http://cdn/a.png']
    assert len(rows) == 1 and rows[0]['address'] == 'http://cdn/a.png'
    assert (tmp_path / 'a.png').is_file()
    assert not (tmp_path / 'api').exists()


def test_grab_keeps_json_file_when_no_path(tmp_path, monkeypatch):
    """Without path JSON is an ordinary answer: it is laid down as status.json, type json."""
    _patch(monkeypatch, {'http://x/status': b'{"ok": true}'})
    [row] = web_grab.web_grab('http://x/status', to=str(tmp_path))
    assert row['type'] == 'json' and (tmp_path / 'status.json').is_file()


def test_grab_percent_name_is_unquoted(tmp_path, monkeypatch):
    """`%20` in the address — a space in the name, not a literal `%20`."""
    _patch(monkeypatch, {'http://x/a%20b.png': PNG})
    [row] = web_grab.web_grab('http://x/a%20b.png', to=str(tmp_path))
    assert (tmp_path / 'a b.png').is_file() and row['file'].endswith('a b.png')
