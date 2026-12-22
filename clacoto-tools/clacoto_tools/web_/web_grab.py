"""A bundle of links → files on disk: the type by the head, not by the extension, UA like a browser's.

Search: download a bundle of links as honest files, real type by head bytes not extension, browser like fetch of pictures
Documentation: web_grab

The face was downloaded from a stock gallery — half of the ".jpg" turned out to be a
Cloudflare page: `is_file()` is true for such scraps, and a trainer later silently learned on
HTML. This module downloads the way sites serve: the contents are checked against the head
(`file_check`), a page instead of a file — an honest refusal in words, not a silent `.jpg`
with a `<html>` tag inside; userAgent — a browser's, otherwise sites hand out a stub; the
JSON answer of an API is unwound by a dotted path into ordinary links.
"""
import httpx

from clacoto_tools.file_.file_check import FILE_CHECK_MAGIC, file_check

# CDN stubs answer "curl-like" UAs with a page instead of a file — hence a real browser UA
# by default (the same edge as `web_peek` with its markers).
WEB_GRAB_UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
               '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')


def web_grab(urls, to='.', *, ua=WEB_GRAB_UA, path='') -> list:
    """Download a bundle of links as honest files: the type by the head, a page — a refusal.

    Search: download links to files with real types, refuse a page when a jpg link serves html, bulk grab of gallery urls

    Args:
        urls: an address or a list of addresses.
        to: the directory to write the files into (it is created).
        ua: the request's User-Agent; by default a browser's — with a stub sites give
            HTML instead of a file, and that is later indistinguishable from a breakage.
        path: a dotted path inside the JSON answer (`query.pages.*.imageinfo.0.thumburl`);
            JSON without a path is not unwound outward and is downloaded as a file.

    Returns:
        a list of {'address', 'file', 'type', 'bytes', 'why'} for every downloaded
        address: `type` — guessed by the head (jpg/png/webp/json/…), `why` is empty
        when a real file came; a page instead of a file — the same list, but with
        `file`: '' and `why`: 'page instead of a file…' — silently saving it under an
        image extension is not allowed.

    ⚠ The head is checked against the extension of the already downloaded file (`file_check`):
    if the site handed out a JSON error disguised as an image — it will show in `why`, not in
    a silent "intact".
    """
    import json as _json
    from pathlib import Path
    from urllib.parse import unquote, urlsplit

    Path(to).mkdir(parents=True, exist_ok=True)
    out: list = []
    with httpx.Client(headers={'User-Agent': ua}, follow_redirects=True,
                      timeout=30) as c:
        queue = [u for u in ([urls] if isinstance(urls, str) else list(urls))]
        while queue:
            u = queue.pop(0)
            data = c.get(u).content
            head = data.lstrip()[:1]
            if path and head in (b'{', b'['):
                links = _cut(_json.loads(data), path.split('.'))
                queue.extend(x for x in (links if isinstance(links, list)
                                         else [links]) if isinstance(x, str))
                continue
            typ = _sniff(data)
            name = unquote(urlsplit(u).path).rsplit('/', 1)[-1]
            entry = {'address': u, 'file': '', 'type': typ or 'unrecognized',
                     'bytes': len(data), 'why': ''}
            if head == b'<':
                entry['type'] = 'html'
                entry['why'] = ('page instead of a file (did the site cut the UA? '
                                   'is the url not about a file?)')
            else:
                if not Path(name).suffix and typ:
                    name += '.' + typ
                p = Path(to) / name
                p.write_bytes(data)
                got = file_check(p)
                if not got['intact']:
                    p.unlink(missing_ok=True)
                    entry['why'] = got['why']
                else:
                    entry['file'], entry['type'] = str(p), typ or entry['type']
            out.append(entry)
    return out


# ── implementation details ──

def _sniff(data: bytes) -> str:
    """The real type by the magic head ('jpg', 'png', 'json', …); unknown — ''."""
    for ext, magic in FILE_CHECK_MAGIC.items():
        if data.startswith(magic) and not (
                ext == 'webp' and data[8:12] != b'WEBP'):
            return 'jpg' if ext == 'jpeg' else ext
    return {'{': 'json', '[': 'json'}.get(data.lstrip()[:1].decode(), '')


def _cut(v, segs: list):
    """A dotted path inside the JSON answer; '*' — walk a list OR the values of a dict
    (with MediaWiki the `pages` keys are the page ids)."""
    if not segs:
        return v
    s, rest = segs[0], segs[1:]
    if s == '*':
        return [_cut(x, rest) for x in (v.values() if isinstance(v, dict) else v)]
    return _cut(v[int(s)] if isinstance(v, list) else v[s], rest)


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser(
        description='A bundle of links into honest files: the type by the head, a browser UA, '
                    'a page instead of a file — a refusal in words.')
    ap.add_argument('urls', nargs='+', help='addresses')
    ap.add_argument('--to', default='.', help='the destination directory')
    ap.add_argument('--ua', default=WEB_GRAB_UA, help="the request's User-Agent")
    ap.add_argument('--path', default='',
                    help='a dotted path in the JSON answer leading to the links')
    ns = ap.parse_args()
    print(json.dumps(web_grab(ns.urls, to=ns.to, ua=ns.ua, path=ns.path),
                     ensure_ascii=False, indent=1))
