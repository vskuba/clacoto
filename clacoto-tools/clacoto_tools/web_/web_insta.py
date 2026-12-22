"""An Instagram profile as a photo source: a list of posts and a download — without a browser.

Search: instagram profile without a browser wall, list and download instagram media, anon instagram post urls
Documentation: web_insta

Since 2024 Instagram gives an anonymous user neither the API nor HTML without a login wall,
but it does give a fully rendered polaris-JSON to a crawler (Googlebot): in the page dump
each post lies as an `XIGPolarisMedia` object with its own `image_versions2.candidates`.
Hence the whole trick: we ask for the page under a search engine's UA, cut the candidates
out of it, take the biggest by pixels.

The rakes that keep this from being a one-liner:
* an ordinary UA gets a 624 KB login stub without any media — only a crawler UA hands out
  the polaris with candidates (the sign of luck: `"taken_at"` in the body);
* `web_shot`/`web_probe` are not needed here: links to the originals are sewn into the dump,
  the browser does not rise at all; a screenshot is a fallback for sites where there are no links;
* `\u0026` inside the dump's JSON strings — the ampersands of the URL signature: without the
  swap to `&` the signature tears, the CDN answers 403;
* the links are signed by IP/UA and short-lived: downloaded means straight into a file,
  reusing a url later is not allowed;
* a carousel: each element has its own `image_versions2`, and the nearest post's `pk` is
  one for all of them higher up the text — we take the last pk before the block and dedup
  by it, otherwise duplicates of one post would pour in as a bundle.
"""
import argparse
import asyncio
import hashlib
import json
import re

# the crawler's UA: under it Instagram hands out the polaris dump with media instead of a login wall.
WEB_INSTA_UA = 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'
WEB_INSTA_TIMEOUT = 30


async def web_insta_posts(url: str, proxy: str = '') -> list[dict]:
    """The list of a profile's/post's media: {pk, taken_at, url, w, h}.

    Search: list instagram posts media urls, instagram media of a profile with dates, instagram post urls and sizes

    url is the address of a profile (https://www.instagram.com/<user>/) or a post. An empty
    list — a page without a polaris dump (a wall): look at web_shot.
    """
    import httpx
    async with httpx.AsyncClient(timeout=WEB_INSTA_TIMEOUT, follow_redirects=True,
                                proxy=proxy or None,
                                headers={'User-Agent': WEB_INSTA_UA}) as c:
        r = await c.get(url if url.startswith('http') else
                        f'https://www.instagram.com/{url.strip("/")}/')
    r.raise_for_status()
    return _parse(r.text)


async def web_insta_download(posts: list[dict], out: str, concurrency: int = 6,
                             proxy: str = '') -> list[dict]:
    """Download the posts' media into the directory out; return the manifest rows.

    Search: download instagram posts to a folder, save instagram media with manifest, bulk download a profile

    The names are sha256[:32] of the contents (as everywhere in a persona's datasets),
    `posts.json` lies next to it with rows {file, pk, taken_at} — a registry of what was
    downloaded, not a run manifest (that one is the project's own, a dict). What is
    already downloaded by hash is not re-downloaded.
    """
    import httpx
    from pathlib import Path
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rows, seen = [], _seen_rows(out)
    async with httpx.AsyncClient(timeout=WEB_INSTA_TIMEOUT, follow_redirects=True,
                                 proxy=proxy or None,
                                 headers={'User-Agent': WEB_INSTA_UA}) as c:
        sem = asyncio.Semaphore(concurrency)

        async def one(b):
            async with sem:
                try:
                    async with c.stream('GET', b['url']) as r:
                        if r.status_code != 200:
                            return {'err': f'HTTP {r.status_code}', 'pk': b['pk']}
                        body = b''
                        async for ch in r.aiter_bytes():
                            body += ch
                except Exception as e:
                    return {'err': type(e).__name__, 'pk': b['pk']}
                h = hashlib.sha256(body).hexdigest()[:32]
                if h in seen:
                    return None
                p = out / f'{h}.jpg'
                p.write_bytes(body)
                seen.add(h)
                return {'file': p.name, 'pk': b['pk'], 'taken_at': b['taken_at']}
        res = await asyncio.gather(*[one(b) for b in posts])
        rows = [r for r in res if r]
    if rows:
        old = out / 'posts.json'
        prev = json.loads(old.read_text()) if old.exists() else []
        old.write_text(json.dumps(prev + rows, ensure_ascii=False, indent=1) + '\n')
    return rows


def _parse(html: str) -> list[dict]:
    """Pick each media from the dump once: the nearest pk before the media block."""
    out, seen = [], set()
    for m in re.finditer(r'"image_versions2":\{"candidates":', html):
        j = _balanced(html, m.end())
        try:
            cands = json.loads(html[m.end():j].replace('\\u0026', '&').replace('\\/', '/'))
        except (json.JSONDecodeError, ValueError):
            continue
        pk = re.findall(r'"pk":"(\d{5,})"', html[max(0, m.start() - 3000):m.start()])
        tk = re.findall(r'"taken_at":(\d+)', html[max(0, m.start() - 3000):m.start()])
        best = max(cands, key=lambda c: c.get('width', 0) * c.get('height', 0))
        key = pk[-1] if pk else best['url'][:64]
        if key in seen:
            continue
        seen.add(key)
        out.append({'pk': pk[-1] if pk else '', 'taken_at': int(tk[-1]) if tk else 0,
                    'url': json.loads(f'"{best["url"]}"'),
                    'w': best.get('width', 0), 'h': best.get('height', 0)})
    return out


def _balanced(s: str, i: int) -> int:
    """The index right after the square array starting at i."""
    depth = 0
    for j in range(i, len(s)):
        if s[j] == '[':
            depth += 1
        elif s[j] == ']':
            depth -= 1
            if depth == 0:
                return j + 1
    raise ValueError('unbalanced array in the dump')


def _seen_rows(out) -> set:
    """Already downloaded hashes: from the registry's names — the extension, as in one(), is not counted."""
    from pathlib import Path
    old = out / 'posts.json'
    return {r['file'].rsplit('.', 1)[0] for r in (json.loads(old.read_text()) if old.exists() else [])}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Photos from an Instagram profile: a list or a download.')
    p.add_argument('url', help='an Instagram profile or post')
    p.add_argument('--out', default='', help='the directory to download into; empty — just a list')
    ns = p.parse_args()
    media = asyncio.run(web_insta_posts(ns.url))
    if ns.out:
        got = asyncio.run(web_insta_download(media, ns.out))
        print(f'downloaded: {len([g for g in got if "err" not in g])}, '
              f'errors: {len([g for g in got if "err" in g])}')
    else:
        print(json.dumps(media, ensure_ascii=False, indent=1))
