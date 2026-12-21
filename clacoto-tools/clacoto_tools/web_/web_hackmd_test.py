"""A test of the contents parser and the HackMD book dump; HTTP is swapped, no network."""
import pytest

from clacoto_tools.web_ import web_hackmd

# Fixture: three shapes of links from a live contents + a duplicate, an anchor, someone
# else's host, an anchor link, a picture and a link inside fenced code.
TOC = """Book Title
===

Contents
---
- [1. Introduction to Acme Pay API](/191T4S03TUW3_BOSw7V5zg)
- [2. Integration Process Flow](/kmlhfCKWR_a6O6YIzgaKEg#flow)
- [1. Again, same note](/191T4S03TUW3_BOSw7V5zg)
- [3. Legacy note](https://hackmd.io/@AcmeAsia/integrationdocs/%2Flonglegacy0note1idX)
- [Status page](https://status.example.com/hackmd-integrations)
- [Top](#contents)

```
[fake note in code](/aaaaaaaaaaaaaaaaaaaaaa)
```
![logo](/bbbbbbbbbbbbbbbbbbbbbb)
"""


def test_toc_keeps_order_dedupes_and_strips_anchors():
    """Three shapes of links fold into an id; a duplicate, an anchor, a foreign host and fenced code — off the list."""
    notes = web_hackmd.web_hackmd_toc(TOC)

    assert [n['note_id'] for n in notes] == [
        '191T4S03TUW3_BOSw7V5zg', 'kmlhfCKWR_a6O6YIzgaKEg',
        '/longlegacy0note1idX']
    assert notes[0]['title'] == '1. Introduction to Acme Pay API'
    assert notes[1]['title'] == '2. Integration Process Flow'


def test_book_downloads_rewrites_index_and_concatenates(monkeypatch, tmp_path):
    """The directory: NN-slug.md per the note count, index.md with local links, all.md with headlines."""
    toc_url = 'https://hackmd.io/@AcmeAsia/integrationdocs/download'

    def fake_get(url, timeout, retries=4):
        if url == toc_url:
            return TOC.encode()
        assert url.endswith('/download')
        return f'body of {url}'.encode()
    monkeypatch.setattr(web_hackmd, '_web_hackmd_get', fake_get)
    monkeypatch.setattr(web_hackmd.time, 'sleep', lambda s: None)

    rows = web_hackmd.web_hackmd_book('https://hackmd.io/@AcmeAsia/integrationdocs',
                                      str(tmp_path))

    assert [r['bytes'] > 0 for r in rows] == [True, True, True]
    assert rows[2]['note_id'] == '/longlegacy0note1idX'
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ['01-1-introduction-to-acme-pay-api.md',
                     '02-2-integration-process-flow.md',
                     '03-3-legacy-note.md', 'all.md', 'index.md']
    index = (tmp_path / 'index.md').read_text()
    assert '(01-1-introduction-to-acme-pay-api.md)' in index
    # the non-duplicate: both links to one note lead into one file; the foreign is untouched
    assert index.count('(01-1-introduction-to-acme-pay-api.md)') == 2
    assert 'https://status.example.com/hackmd-integrations' in index
    assert '(/bbbbbbbbbbbbbbbbbbbbbb)' in index
    allmd = (tmp_path / 'all.md').read_text()
    assert allmd.count('# 1. Introduction to Acme Pay API') == 1
    assert allmd.count('body of https://hackmd.io/') == 3


def test_book_skips_dead_note_keeps_others(monkeypatch, tmp_path):
    """A fetched-down note — a row with an empty path, not the fall of the whole dump."""
    def fake_get(url, timeout, retries=4):
        if url.endswith('/book/download'):
            return TOC.encode()
        if 'kmlhfCKWR' in url:
            raise RuntimeError('https://hackmd.io/kmlhfCKWR_a6O6YIzgaKEg/download: HTTP 404')
        return b'x'
    monkeypatch.setattr(web_hackmd, '_web_hackmd_get', fake_get)
    monkeypatch.setattr(web_hackmd.time, 'sleep', lambda s: None)

    rows = web_hackmd.web_hackmd_book('https://hackmd.io/@u/book', str(tmp_path))

    assert [r['path'] != '' for r in rows] == [True, False, True]
    assert not (tmp_path / '02-2-integration-process-flow.md').exists()
    # a broken link index.md keeps external, not local
    assert '(/kmlhfCKWR_a6O6YIzgaKEg#flow)' in (tmp_path / 'index.md').read_text()


def test_get_retries_network_but_not_404(monkeypatch):
    """A connect error is outlasted by a repeat, a 404 is repeated no more than one code."""
    import httpx
    calls = []

    def flaky(url, **kw):
        calls.append(url)
        if len(calls) == 1:
            raise httpx.ConnectError('boom')
        return httpx.Response(200, content=b'markdown', request=httpx.Request('GET', url))
    monkeypatch.setattr(web_hackmd.httpx, 'get', flaky)
    monkeypatch.setattr(web_hackmd.time, 'sleep', lambda s: None)

    assert web_hackmd._web_hackmd_get('https://hackmd.io/x/download', 5) == b'markdown'
    assert len(calls) == 2

    calls.clear()

    def dead(url, **kw):
        calls.append(url)
        return httpx.Response(404, request=httpx.Request('GET', url))
    monkeypatch.setattr(web_hackmd.httpx, 'get', dead)

    with pytest.raises(RuntimeError, match='HTTP 404'):
        web_hackmd._web_hackmd_get('https://hackmd.io/gone/download', 5)
    assert len(calls) == 1
