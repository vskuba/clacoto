"""Full-size photos of a gallery page: a list and a download — without a browser.

Search: full size photos from a gallery page, list and download originals without a browser, lazy thumbnails to real files

Profiles and catalogs (Acme and surroundings) hand out in HTML thumbnails with lazy
markup: `data-src`/`data-full`/`data-original`/`srcset` lie next to `src`, and the original
is the same file without the thumbnail suffix (`x-s.jpg` → `x.jpg`). By hand this is each
time the same squeeze with a regex and guessing the suffix; here it is one call.

The rakes that keep this from being one regex over `src`:
* `src` almost everywhere is a thumbnail: the original lives in `data-*` or in the biggest
  `srcset` branch; you must look at all the tag's candidates, not the first one;
* the thumbnail suffixes (`-s`, `-thumb`, `-200x…`) differ from site to site: the original is
  derived by squeezing, and if there is no suffix-less link in the dump — it is GUESSED: you
  must download with a rollback to the actual variant on 404;
* the file names on such sites are already a hash of the contents: we save those too,
  collisions are rare and cured by the `-1` suffix;
* `srcset` lists variants comma-separated with descriptors (`640w`) — we take the address
  without the descriptor, duplicates of one shot merge by the stem of the name.
"""
import argparse
import asyncio
import json
import re
from urllib.parse import urljoin

# lazy-loading attributes: the original is there, `src` is usually a thumbnail
WEB_GALLERY_ATTRS = ('data-src', 'data-full', 'data-original', 'data-orig',
                    'data-lazy', 'src', 'srcset', 'data-srcset')
# the thumbnail suffix before the extension: `-s`, `-thumb`, `-200x200`, `_small`, `@2x`
WEB_GALLERY_SUF = r'(?:[-_](?:s|tn|thumb|small|medium|\d{2,4}x\d{2,4})|@2x)$'
# the page's utility graphics: logos and lazy-loading stubs do not go into the selection
WEB_GALLERY_SKIP = ('.svg', '.ico')
WEB_GALLERY_UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
WEB_GALLERY_TIMEOUT = 30


async def web_gallery(url: str) -> list[dict]:
    """Photos of a gallery page: [{'url': the full-size or guessed original,
    'fallback': the actual variant from the dump, if the original was guessed}, ...].

    Search: list gallery page photo urls, full size originals from a page, photo urls of a profile gallery

    Duplicates of one photo (a thumbnail + the original, `src` + `srcset`) merge by the stem
    of the name; a variant without a suffix beats a guessed one. An empty list — a page
    without a gallery.
    """
    import httpx
    async with httpx.AsyncClient(timeout=WEB_GALLERY_TIMEOUT,
                                 follow_redirects=True,
                                 headers={'User-Agent': WEB_GALLERY_UA}) as c:
        r = await c.get(url)
        r.raise_for_status()
        html = r.text
    out: dict[str, dict] = {}
    for tag in re.findall(r'<img[^>]*>', html, re.I):
        attrs = dict(re.findall(
            r'\b(src|srcset|data-[a-z-]+)\s*=\s*"([^"]+)"', tag, re.I))
        cand = [x.strip().split(' ')[0] for v in attrs.values() for x in v.split(',')
                if '.' in x and not x.lower().endswith(WEB_GALLERY_SKIP)]
        for u in cand:
            orig, guess = _original(urljoin(url, u.split('?')[0]))
            key = orig.rsplit('/', 1)[-1]
            if key not in out or (out[key]['fallback'] and not guess):
                out[key] = {'url': orig, 'fallback': guess}
    return list(out.values())


async def web_gallery_download(items: list[dict], out: str,
                               concurrency: int = 6) -> list[dict]:
    """Download the photos into the directory out; return rows {file, url} (errors — {'err'}).

    Search: download the gallery photos to a folder, save gallery originals with manifest, bulk save page photos

    What is already downloaded is not re-downloaded by name, `gallery.json` is appended to.
    The guessed original is checked by deed: on 404 we take `fallback`, rather than silently
    falling over.
    """
    import httpx
    from pathlib import Path
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    old = out / 'gallery.json'
    prev = json.loads(old.read_text()) if old.exists() else []
    seen = {r['file'] for r in prev}

    async def one(c, b):
        name = b['url'].rsplit('/', 1)[-1]
        if name in seen:
            return None
        urls = [b['url']] + ([b['fallback']] if b['fallback'] else [])
        for u in urls:
            try:
                r = await c.get(u)
                if r.status_code != 200:
                    continue
                stem = name.rsplit('.', 1)[0]
                ext = name.rsplit('.', 1)[1]
                final = name if name not in seen else f'{stem}-{len(seen)}.{ext}'
                (out / final).write_bytes(r.content)
                seen.add(final)
                return {'file': final, 'url': u}
            except Exception:
                continue
        return {'err': name}

    async with httpx.AsyncClient(timeout=WEB_GALLERY_TIMEOUT,
                                 follow_redirects=True,
                                 headers={'User-Agent': WEB_GALLERY_UA}) as c:
        sem = asyncio.Semaphore(concurrency)

        async def gated(b):
            async with sem:
                return await one(c, b)
        res = await asyncio.gather(*[gated(b) for b in items])
    rows = [r for r in res if r and 'err' not in r]
    errs = [{'err': r['err']} for r in res if r and 'err' in r]
    if rows:
        old.write_text(json.dumps(prev + rows, ensure_ascii=False, indent=1) + '\n')
    return rows + errs


# ── implementation details ──

def _original(url: str) -> tuple[str, str]:
    """(the original, the guess): the name without the thumbnail suffix; the guess is the url
    itself if there was no suffix-less link in the dump (the suffix squeezed, the original guessed)."""
    name = url.rsplit('/', 1)[-1]
    if '.' not in name:  # a file without an extension (the `v1.2/photo` directory): nothing to squeeze
        return url, ''
    stem, ext = name.rsplit('.', 1)
    base = re.sub(WEB_GALLERY_SUF, '', stem)
    orig = url.rsplit('/', 1)[0] + '/' + base + '.' + ext
    return orig, ('' if base == stem else url)


if __name__ == '__main__':
    p = argparse.ArgumentParser(
        description='Photos from a gallery page: full-size links (thumbnails are unwound '
                    'to originals) and downloading into a directory.')
    p.add_argument('url', help='a page with a gallery')
    p.add_argument('--out', default='', help='the directory to download into; empty — a list')
    p.add_argument('--limit', type=int, default=0, help='no more than N photos')
    ns = p.parse_args()
    media = asyncio.run(web_gallery(ns.url))
    if ns.limit:
        media = media[:ns.limit]
    if ns.out:
        got = asyncio.run(web_gallery_download(media, ns.out))
        print(f'downloaded: {len([g for g in got if "err" not in g])}, '
              f'errors: {len([g for g in got if "err" in g])}')
    else:
        print(json.dumps(media, ensure_ascii=False, indent=1))
