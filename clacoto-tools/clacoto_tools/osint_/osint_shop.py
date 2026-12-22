"""A shop's assortment through the sitemap: what it sells when the shelf is closed.

Search: what a shop sells when the shelf is closed, product list through a sitemap, assortment of a shopify store without access
Documentation: osint_traces

Shopify's `/products.json` answers a script with 403, but
`sitemap_products_1.xml` is open to all: inside are `<image:title>` entries with
product names and `<loc>` with handles; other engines do the same — the sitemap
is built by the shop itself for crawlers and not hidden behind the CDN. For
signboard matching (the same "Ariete": whose goods sit on a foreign domain —
glasses or kettles) this is the only cheap way to see the whole assortment
without scrolling the shelf. Here — the platform, the sitemap list, counters
and a name sample; model numbers come from names in a separate function.

## What is here

* `osint_shop_map` — the platform, sitemaps, the product count, name and
  collection samples;
* `osint_shop_models` — SKU-style numbers from a list of names, as a counter.

⚠ Sitemap ≠ catalog: it drops what was delisted, not what was deleted; it can
stay silent next to a live shelf.
⚠ The platform is guessed by markup markers — a homegrown template on a
foreign engine will report the foreign engine; cross-check with cookies and
the front end.
"""
import argparse
import re
from urllib.parse import urljoin, urlparse

import httpx

OSINT_SHOP_UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Chrome/120'}
OSINT_SHOP_PLATFORM = {
    'shopify': ('cdn.shopify.com', 'myshopify', 'Shopify.shop'),
    'opencart': ('index.php?route=', 'cart/information'),
    'woocommerce': ('wp-content/plugins/woocommerce', 'woocommerce'),
    'prestashop': ('prestashop', 'module/'),
    'okaycms': ('OkayCMS', 'catalog/view'),
    'tilda': ('tilda.cc', 'tildastat'),
}
OSINT_SHOP_SITEMAP = re.compile(r'^\s*(?:Sitemap|sitemap)\s*:\s*(\S+)', re.M)
OSINT_SHOP_LOC = re.compile(r'<loc>\s*([^<\s]+)\s*</loc>')
OSINT_SHOP_TITLE = re.compile(r'<image:title>\s*(?:<!\[CDATA\[)?(.*?)'
                              r'(?:\]\]>)?\s*</image:title>', re.S)
# An SKU number: 3–6 digits, an optional tail after a dash or a slash.
OSINT_SHOP_MODEL = re.compile(r'\b\d{3,6}(?:[-/]\d{2,4})?\b')


def osint_shop_map(url: str, *, timeout: float = 20.0,
                   pages: int = 6) -> dict:
    """The assortment map: platform, sitemaps, product count, samples.

    Search: assortment map of a shop, platform and product count and samples, what does this store sell

    Args:
        url: any shop address (a scheme is needed; a bare name gets http://).
        timeout: seconds per request.
        pages: the most product-sitemaps to read (Shopify paginates them).

    Returns:
        {'ok': anything at all, 'domain': …, 'platform': '…'| '',
         'sitemaps': {'products': […], 'collections': […], 'other': […]},
         'products': int, 'titles': [up to 80], 'handles': [up to 40],
         'collections': [up to 60], 'error': in words}
    """
    if '://' not in url:
        url = 'https://' + url
    root = '%s://%s' % urlparse(url)[:2]
    out = {'ok': False, 'domain': urlparse(url).netloc, 'platform': '',
           'sitemaps': {'products': [], 'collections': [], 'other': []},
           'products': 0, 'titles': [], 'handles': [], 'collections': [],
           'error': ''}
    try:
        page = httpx.get(url, headers=OSINT_SHOP_UA, follow_redirects=True,
                         timeout=timeout).text
        robots = httpx.get(urljoin(root, '/robots.txt'), headers=OSINT_SHOP_UA,
                           follow_redirects=True, timeout=timeout).text
    except httpx.HTTPError as e:
        out['error'] = f'{type(e).__name__}'
        return out
    for name, marks in OSINT_SHOP_PLATFORM.items():
        if any(m in page for m in marks):
            out['platform'] = name
            break
    maps = OSINT_SHOP_SITEMAP.findall(robots) or [urljoin(root, '/sitemap.xml')]
    for m in maps:
        try:
            body = httpx.get(m, headers=OSINT_SHOP_UA, follow_redirects=True,
                             timeout=timeout).text
        except httpx.HTTPError:
            continue
        kids = OSINT_SHOP_LOC.findall(body)
        if kids and ('<sitemapindex' in body or all(k.endswith('.xml')
                                                    or 'from=' in k for k in kids)):
            for k in kids:
                kind = ('products' if 'product' in k else
                        'collections' if 'collect' in k or 'categor' in k
                        else 'other')
                out['sitemaps'][kind].append(k)
        else:
            kind = ('products' if 'product' in m else
                    'collections' if 'collect' in m or 'categor' in m
                    else 'other')
            out['sitemaps'][kind].append(m)
    for s in out['sitemaps']['products'][:pages]:
        try:
            body = httpx.get(s, headers=OSINT_SHOP_UA, follow_redirects=True,
                             timeout=timeout).text
        except httpx.HTTPError:
            continue
        out['products'] += len(OSINT_SHOP_LOC.findall(body))
        out['titles'] += OSINT_SHOP_TITLE.findall(body)
        out['handles'] += [k.rsplit('/', 1)[-1]
                           for k in OSINT_SHOP_LOC.findall(body)]
    for s in out['sitemaps']['collections'][:pages]:
        try:
            body = httpx.get(s, headers=OSINT_SHOP_UA, follow_redirects=True,
                             timeout=timeout).text
        except httpx.HTTPError:
            continue
        out['collections'] += [k.rsplit('/', 1)[-1]
                               for k in OSINT_SHOP_LOC.findall(body)]
    out['titles'] = list(dict.fromkeys(t.strip() for t in out['titles']))[:80]
    out['handles'] = list(dict.fromkeys(out['handles']))[:40]
    out['collections'] = list(dict.fromkeys(
        c for c in out['collections'] if c and c != 'collections'))[:60]
    out['ok'] = bool(out['titles'] or out['handles'] or out['collections']
                     or out['platform'])
    return out


def osint_shop_models(titles: list) -> dict:
    """SKU numbers from product titles: token -> how often it occurs.

    Search: sku numbers from product titles, model numbers that repeat across listings, brand numbering tokens from titles

    Numbers like `156`, `14960-051`, `4179` are a brand's model numbering;
    repeating across storefronts, it ties them tighter than domains.

    Args:
        titles: a list of titles (usually `osint_shop_map()['titles']`).

    Returns:
        {'tokens': {number: occurrences}, 'count': int} — by descending hits.
    """
    tokens: dict[str, int] = {}
    for t in titles:
        for m in OSINT_SHOP_MODEL.findall(t):
            tokens[m] = tokens.get(m, 0) + 1
    top = dict(sorted(tokens.items(), key=lambda x: -x[1]))
    return {'tokens': top, 'count': len(top)}


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('url')
    _a = _P.parse_args()
    _res = osint_shop_map(_a.url)
    print('platform:', _res['platform'] or '?', '| products in sitemap:',
          _res['products'], '| model tokens:',
          osint_shop_models(_res['titles'])['count'], '|', _res['error'])
    print('collections:', ', '.join(_res['collections']) or '—')
    for _t in _res['titles'][:20]:
        print(' •', _t)
    raise SystemExit(0 if _res['ok'] else 1)
