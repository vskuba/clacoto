"""
Reverse image search: "where else is this picture online" without accounts.

Search: reverse image search without accounts, where else is this picture online, search a photo by image
Documentation: media_image_sbi

Reverse-search engines have no API for anonymous users but have mousetraps for
everyone: every search link accepts **an image by URL**, not only a form
upload — which is the mousetrap we use. The file first flies to a file host
(`image_sbi_host`, catbox — no login, no keys), then a browser container walks
each link and reads the results as a page.

What an engine can answer anonymously differs, and the tool honestly tells it
apart in `status`:

* `bing` — `cbir=sbi&imgurl=`: returns clusters of "similar" with domains; it
  finds one's own face poorly (generic themes instead of the person), goods —
  decently;
* `yandex` — `rpt=imageview&url=`: stubbornly demands the image address open
  without a redirect with content-type `image/*`; answers "not found" with
  honest text, not a captcha;
* `lens` — `lens.google.com/uploadbyurl?url=`: the most stubborn on faces, but
  from datacenter addresses and redcarpet proxies it goes to `/sorry` (a human
  captcha) — that is `blocked`, not "nothing there"; silently confusing them
  means burying the lead.

The reading rule: an empty result and a no-go are **different answers**.
`nothing` closes the direction, `blocked` calls for changing the exit address
(`web_proxy` checks fitness the same way). Engines that need a JS form loader
(facecheck and friends) are not invited here: the container runs no arbitrary
JS — their direction is not fixed by it.

Related: `browser_http` (transport), `image_body` (the shape passport when the
engine is deaf), `web_probe` (the same page without a browser).
"""

import argparse
import secrets
import urllib.parse
import urllib.request

from clacoto_tools.browser.browser_http import (browser_http_close, browser_http_goto,
                                   browser_http_open, browser_http_wait)

IMAGE_SBI_HOST_URL = 'https://catbox.moe/user/api.php'
IMAGE_SBI_ENGINES = ('bing', 'yandex', 'lens')

# What in the text means "captcha/not letting through" and what means "empty".
# Each engine's empty answer in its own words; `Find an image: пусто` is Yandex's
# verdict — the Russian markers below are matched text, kept as is.
IMAGE_SBI_BLOCKED = ('/sorry', 'captcha', 'unusual traffic', 'Подтвердите, что запросы')
IMAGE_SBI_EMPTY = ('no results', 'did not match', 'не найдено', 'ничего не найдено',
             'не удалось найти', 'find an image: пусто')

# Social networks whose links we hunt in the results: the tool exists for them.
IMAGE_SBI_SITES = ('facebook.com', 'instagram.com', 'linkedin.com', 'tiktok.com',
             'x.com', 'twitter.com', 'ok.ru', 'vk.com')


def image_sbi_host(src) -> str:
    """The file on a file host, a link outward (or '' — the host is silent).

    Search: upload the file to a host and get a link, host the image for search, public link of a picture

    A link is exactly what is needed: every anonymous reverse-search handle
    takes the image **by URL**. Form upload is unavailable in the container —
    a multipart conspiracy is the only way here. The cat (catbox) keeps files
    forever without a key; your own host is preferable wherever it exists.
    """
    from pathlib import Path

    body = (f'--x\r\nContent-Disposition: form-data; name="reqtype"\r\n\r\n'
            f'fileupload\r\n--x\r\nContent-Disposition: form-data; '
            f'name="fileToUpload"; filename="{Path(src).name}"\r\n'
            f'Content-Type: application/octet-stream\r\n\r\n')
    body = body.encode() + Path(src).read_bytes() + b'\r\n--x--\r\n'
    req = urllib.request.Request(IMAGE_SBI_HOST_URL, data=body, headers={
        'Content-Type': 'multipart/form-data; boundary=x',
        'User-Agent': 'Mozilla/5.0'})
    try:
        return urllib.request.urlopen(req, timeout=60).read().decode().strip()
    except Exception:
        return ''


def image_sbi_search(src, engines: tuple = IMAGE_SBI_ENGINES, browser: str = '') -> dict:
    """The picture into each engine: `{engine: {status, note, links}}`.

    Search: search the picture in each engine, reverse image search across engines, where does this image appear

    `src` — a file (it will fly to the host) or already a link. `status`: `ok`
    — results present, `nothing` — the engine said "empty", `blocked` — a
    captcha (change the exit address, not the direction), `error` — never
    asked. `links` — social-network links from the results, only those:
    aggregator junk does not help the solution.
    """
    url = src if str(src).startswith('http') else image_sbi_host(src)
    if not url:
        return {e: {'status': 'error', 'note': 'could not upload the image',
                    'links': []} for e in engines}

    return {e: _engine(e, url, browser) for e in engines}


def image_sbi_main(argv: list[str] | None = None) -> int:
    """CLI: python -m clacoto_tools.media_.image_.image_sbi SRC [--engines …] [--browser …] [--host-only] —
    reverse image search from the command line.

    Search: reverse image search from the command line, find where a picture appears online as cli, search a photo by image in the shell

    """
    parser = argparse.ArgumentParser(description='reverse image search')
    parser.add_argument('src', help='a file or a link to the picture')
    parser.add_argument('--engines', default=','.join(IMAGE_SBI_ENGINES))
    parser.add_argument('--browser', default='', help='the container address')
    parser.add_argument('--host-only', action='store_true',
                        help='only upload to the host')
    args = parser.parse_args(argv)

    if args.host_only:
        print(image_sbi_host(args.src) or 'the host is silent')
        return 0

    for eng, r in image_sbi_search(args.src, tuple(args.engines.split(',')),
                             args.browser).items():
        print(f'{eng:8} {r["status"]:8} {r["note"]}')
        for l in r['links']:
            print(f'         {l}')

    return 0


def _engine(engine: str, url: str, browser: str) -> dict:
    addr = {'bing': f'https://www.bing.com/images/search?view=detailv2&iss=sbi'
                    f'&form=SBIVSP&sbisrc=UrlPasteBox&q=imgurl:{url}',
            'yandex': 'https://yandex.com/images/search?rpt=imageview&url='
                      + urllib.parse.quote(url, safe=''),
            'lens': 'https://lens.google.com/uploadbyurl?url='
                    + urllib.parse.quote(url, safe='')}[engine]

    try:
        sid = browser_http_open(f'sbi-{engine}-{secrets.token_hex(3)}', '', browser)
    except Exception as e:
        # the container did not open — that is `error` for the engine, not a failure of all of image_sbi_search
        return {'status': 'error', 'note': str(e)[:120], 'links': []}
    try:
        browser_http_goto(sid, addr, 'domcontentloaded', 90000)
        page = browser_http_wait(sid, 'Image', tries=6)
        sites = [l['href'] for l in (page.get('links') or [])
                 if any(t in (l.get('href') or '') for t in IMAGE_SBI_SITES)][:20]
    except Exception as e:
        return {'status': 'error', 'note': str(e)[:120], 'links': []}
    finally:
        browser_http_close(sid)

    text = ((page or {}).get('text') or '').lower()
    if not text:
        return {'status': 'error', 'note': 'the page did not read', 'links': []}
    # comparing in lower(): markers like «Подтвердите, что запросы» start uppercase —
    # otherwise the yandex captcha would never have given status blocked
    blocked = next((m for m in IMAGE_SBI_BLOCKED if m.lower() in text), '')
    if blocked:
        return {'status': 'blocked', 'note': blocked, 'links': []}

    # The recognition heading ('Image appears to contain', a film title) IS
    # the answer: it matters more than the links anonymous results almost never have.
    topic = next((l[3:] for l in ((page or {}).get('text') or '').splitlines()
                  if l.startswith('## ') and not l[3:].startswith('Image appears')), '')
    empty = next((m for m in IMAGE_SBI_EMPTY if m in text), '')
    if empty and not (sites or topic):
        return {'status': 'nothing', 'note': empty, 'links': []}

    return {'status': 'ok', 'note': (topic or empty or 'results present')[:100],
            'links': sites}


if __name__ == '__main__':
    raise SystemExit(image_sbi_main())
