"""Keys outward: what a page hands the world in its scripts — pixels, captchas, maps, payments.

Search: api keys inside a site's scripts, what keys does a page hand the world, third party trackers and payments found in js
Documentation: osint_traces

Web storefronts are interesting for more than their signboards: their JS holds
captcha sitekeys, map keys, pixel ids, Tilda forms and payment gateway
credentials. The same formskey feeds two roots, one pixel — two farms: a key
ties together what scattered across domains. Collecting this by hand means
hunting regexes anew each time; here — a mask registry and one call per page.

## What is here

* `osint_keys_harvest` — a page (and, if asked, its external scripts) → a dict
  of found keys by type;
* `osint_keys_sweep` — the same hunt over a batch of URLs, one row per URL.

⚠⚠ A find is not a publication: some ids (GTM, AdRiver, phone numbers) are by
agreement left out of reports; what to publish stays the analyst's call — the
tool only finds.
⚠ Keys from minified bundles may appear in several forms — types are collapsed
into sets, order inside is not shown.
"""
import argparse
import re
from urllib.parse import urljoin

import httpx

OSINT_KEYS_UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Chrome/120'}
# External scripts per page in deep mode: more is a portal, not a storefront.
OSINT_KEYS_DEEP_MAX = 12
OSINT_KEYS_SRC = re.compile(r'<script[^>]*\bsrc\s*=\s*["\']?([^"\'\s>]+)', re.I)

# Type → masks; the first non-empty group is the value, with no groups — the whole find.
OSINT_KEYS = {
    'recaptcha': (r'sitekey["\']?\s*[=:]\s*["\']([A-Za-z0-9_-]{20,})',
                  r'recaptcha/api\.js\?render=([A-Za-z0-9_-]{20,})',
                  r'grecaptcha\.execute\(["\']([A-Za-z0-9_-]{20,})'),
    'maps': (r'(AIza[0-9A-Za-z_-]{35})',),
    'yandex_map': (r'apikey=([A-Za-z0-9_-]{10,})',),
    'gtm': (r'(GTM-[A-Z0-9]{4,10})',),
    'ga4': (r'(G-[A-Z0-9]{6,12})',),
    'ua': (r'(UA-\d{6,10}(?:-\d{1,2})?)',),
    'fb_pixel': (r"fbq\(\s*['\"]init['\"]\s*,\s*['\"](\d{6,})['\"]",
                 r'connect\.facebook\.net/en_US/fbevents\.js'),
    'clarity': (r"clarity\(\s*['\"]set['\"]\s*,\s*['\"]([a-z0-9]{6,12})['\"]",
                r'clarity\.ms/([a-z0-9]{6,12})/js'),
    'tiktok': (r"ttq\.load\(\s*['\"]([A-Za-z0-9]{6,})['\"]",
               r"pixelId['\"]?\s*[=:]\s*['\"]?(\d{10,})"),
    # the standard snippet is `.../c/hotjar-<id>.js`, the old layout — `.../<n>/<id>`
    'hotjar': (r'static\.hotjar\.com/(?:\d+/|c/hotjar-)(\d{4,10})',),
    'tilda_forms': (r'forms\.tilda\.cc/forms/([a-z0-9-]{6,48})/submit',),
    'gateway': (r'((?:auth|pay)\.pay\.ua|api\.payport\.ua|secure\.wayforpay\.com'
                r'|api\.fondy\.ua|fund\.raiffeisen\.ru|payment\.privatbank\.ua'
                r'|pay\.lionbridge\.com)',),
    'merchant': (r'(?:merchant|shopId|storeName)["\']?\s*[=:]\s*["\']'
                 r'([A-Za-z0-9._-]{4,48})',),
    'yandex_metrica': (r'(?:mc\.yandex\.ru/metrika/(?:watch|tag)\.js'
                       r'|ym\(\s*["\']?(\d{4,10}))',),
    'sentry': (r'(?:sentry\.io/[^"\']*?[?&]key=|DSN["\']?\s*[=:]\s*["\']?'
               r'https://([a-z0-9]{20,})@[a-z0-9.-]+/[0-9]+)',),
}


def osint_keys_harvest(url: str, *, deep: bool = False,
                       timeout: float = 20.0) -> dict:
    """One page: keys from the markup and, if `deep`, from its external scripts.

    Search: keys from a page and its external scripts, harvest api keys from markup, which trackers and widgets does the page load

    Args:
        url: the page address.
        deep: pull the external `<script src>` (up to `OSINT_KEYS_DEEP_MAX`) and
            search inside them too.
        timeout: seconds per request.

    Returns:
        {'ok': anything at all, 'url': …, 'found': {type: [values]},
         'sources': [{url, kinds: [types]}], 'error': in words}
    """
    found: dict[str, list] = {}
    sources = []

    def hunt(where: str, body: str):
        got = []
        for kind, masks in OSINT_KEYS.items():
            for mask in masks:
                for m in re.finditer(mask, body):
                    val = next((g for g in m.groups() if g), m.group(0))
                    if val not in found.setdefault(kind, []):
                        found[kind].append(val)
                        got.append(kind)
        if got:
            sources.append({'url': where, 'kinds': sorted(set(got))})

    try:
        r = httpx.get(url, headers=OSINT_KEYS_UA, follow_redirects=True,
                      timeout=timeout)
    except httpx.HTTPError as e:
        return {'ok': False, 'url': url, 'found': {}, 'sources': [],
                'error': f'{type(e).__name__}'}
    hunt(url, r.text)
    if deep:
        for src in list(dict.fromkeys(
                OSINT_KEYS_SRC.findall(r.text)))[:OSINT_KEYS_DEEP_MAX]:
            where = urljoin(str(r.url), src)
            try:
                body = httpx.get(where, headers=OSINT_KEYS_UA,
                                 follow_redirects=True, timeout=timeout).text
            except httpx.HTTPError:
                continue
            hunt(where, body)
    return {'ok': bool(found), 'url': url,
            'found': {k: v for k, v in found.items() if v},
            'sources': sources, 'error': ''}


def osint_keys_sweep(urls: list, *, deep: bool = False,
                     timeout: float = 20.0) -> dict:
    """A batch of URLs — the hunt one by one; one row each, farming no bans.

    Search: keys hunt over a batch of urls, one row per site of the key sweep, farm third party keys without bans

    Args:
        urls: the page addresses.
        deep: see `osint_keys_harvest`.
        timeout: seconds per request.

    Returns:
        {'ok': anything anywhere, 'rows': [{url, found, error}]}
    """
    rows = []
    for u in urls:
        res = osint_keys_harvest(u, deep=deep, timeout=timeout)
        rows.append({'url': res['url'], 'found': res['found'],
                     'error': res['error']})
    return {'ok': any(r['found'] for r in rows), 'rows': rows}


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('url')
    _P.add_argument('--deep', action='store_true',
                    help='peek into external scripts')
    _a = _P.parse_args()
    _res = osint_keys_harvest(_a.url, deep=_a.deep)
    for _k, _vals in sorted(_res['found'].items()):
        for _v in _vals:
            print(f'{_k:<14} {_v}')
    for _s in _res['sources']:
        print('#', _s['url'], '→', ','.join(_s['kinds']))
    if _res['error']:
        print('failed:', _res['error'])
    raise SystemExit(0 if _res['ok'] else 1)
