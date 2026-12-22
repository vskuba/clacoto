"""Tests for `osint_shop` — offline: the assortment map over sitemaps on a fake httpx.

Checked are platform guessing by markers, robots and sitemapindex parsing,
sitemap sorting by kind, counters/samples with dedup and the `pages` limit,
network errors, and SKU numbers from titles.
"""
import httpx
import pytest

import clacoto_tools.osint_.osint_shop as shop
from clacoto_tools.osint_.osint_shop import osint_shop_map, osint_shop_models

ROOT = 'https://shop-a.example'
PRODUCTS_1 = ('<urlset><url><loc>' + ROOT + '/products/item-156</loc>'
              '<image:title><![CDATA[Ariete 156]]></image:title></url>'
              '<url><loc>' + ROOT + '/products/item-201</loc>'
              '<image:title>Ariete 201</image:title></url></urlset>')
PRODUCTS_2 = ('<urlset><url><loc>' + ROOT + '/products/tea-99</loc>'
              '<image:title><![CDATA[Ariete 156]]></image:title></url></urlset>')
COLLECTIONS = ('<urlset><url><loc>' + ROOT + '/collections</loc></url>'
               '<url><loc>' + ROOT + '/collections/kitchen</loc></url></urlset>')
INDEX = ('<sitemapindex>'
         f'<sitemap><loc>{ROOT}/sitemap_products_1.xml</loc></sitemap>'
         f'<sitemap><loc>{ROOT}/sitemap_products_2.xml</loc></sitemap>'
         f'<sitemap><loc>{ROOT}/sitemap_collections_1.xml</loc></sitemap>'
         f'<sitemap><loc>{ROOT}/sitemap_pages_1.xml</loc></sitemap>'
         '</sitemapindex>')
ROBOTS = 'User-agent: *\nDisallow:\nSitemap: ' + ROOT + '/sitemap.xml\n'


# ————— the map —————

def test_map_shopify_index_products_and_titles(monkeypatch):
    """The index from robots: products, titles (CDATA too) and handles collected, the platform guessed."""
    _patch(monkeypatch, _get(_shopify_table()))
    res = osint_shop_map('shop-a.example/cart')
    assert res['error'] == '' and res['ok']
    assert res['domain'] == 'shop-a.example' and res['platform'] == 'shopify'
    assert res['products'] == 3
    assert res['titles'] == ['Ariete 156', 'Ariete 201']        # dedup keeping order
    assert res['handles'] == ['item-156', 'item-201', 'tea-99']
    assert res['sitemaps'] == {
        'products': [ROOT + '/sitemap_products_1.xml', ROOT + '/sitemap_products_2.xml'],
        'collections': [ROOT + '/sitemap_collections_1.xml'],
        'other': [ROOT + '/sitemap_pages_1.xml']}


def test_map_robots_absent_falls_back_to_default_sitemap(monkeypatch):
    """No `Sitemap:` in robots — walk `/sitemap.xml`; an index is guessed by `.xml` in locs."""
    _patch(monkeypatch, _get({
        ROOT: '<html>index.php?route=common/home</html>',  # opencart
        ROOT + '/robots.txt': 'User-agent: *\n',
        ROOT + '/sitemap.xml': '<sitemapindex>'
                               f'<sitemap><loc>{ROOT}/sitemap_products.xml</loc></sitemap>'
                               '</sitemapindex>',
        ROOT + '/sitemap_products.xml': PRODUCTS_1,
    }))
    res = osint_shop_map(ROOT)
    assert res['platform'] == 'opencart'
    assert res['products'] == 2 and res['handles'] == ['item-156', 'item-201']


def test_map_direct_named_sitemap_without_index(monkeypatch):
    """robots points straight at a product-sitemap (not an index) — it counts too and parses."""
    _patch(monkeypatch, _get({
        ROOT: '<html>prestashop</html>',
        ROOT + '/robots.txt': 'Sitemap: ' + ROOT + '/sitemap_products_1.xml\n',
        ROOT + '/sitemap_products_1.xml': PRODUCTS_1,
    }))
    res = osint_shop_map(ROOT)
    assert res['platform'] == 'prestashop'
    assert res['products'] == 2 and res['titles'] == ['Ariete 156', 'Ariete 201']
    assert res['sitemaps']['products'] == [ROOT + '/sitemap_products_1.xml']


def test_map_collections_excludes_the_collections_root_itself(monkeypatch):
    """The service loc `.../collections` drops out of collections, labels remain."""
    _patch(monkeypatch, _get(_shopify_table()))
    res = osint_shop_map('shop-a.example/')
    assert res['collections'] == ['kitchen']


def test_map_pages_limits_product_sitemaps(monkeypatch):
    """`pages=2` — the third product-sitemap is never called, the counter covers two."""
    table = _shopify_table()
    table[ROOT + '/sitemap.xml'] = INDEX.replace(
        '</sitemapindex>',
        f'<sitemap><loc>{ROOT}/sitemap_products_3.xml</loc></sitemap></sitemapindex>')
    table[ROOT + '/sitemap_products_3.xml'] = 'must-not-be-fetched'
    get = _get(table)
    _patch(monkeypatch, get)
    res = osint_shop_map(ROOT, pages=2)
    assert ROOT + '/sitemap_products_3.xml' not in [c['url'] for c in get.calls]
    assert res['products'] == 3


def test_map_network_error_short_circuits(monkeypatch):
    """A failure on the first load — `{error: ConnectError}`, ok=False, nothing else is called."""
    get = _get({}, always=httpx.ConnectError('unreachable'))
    _patch(monkeypatch, get)
    res = osint_shop_map(ROOT)
    assert not res['ok'] and res['error'] == 'ConnectError' and len(get.calls) == 1


def test_map_titles_cap_at_eighty(monkeypatch):
    """The title sample is cut at the limit of 80 — memory does not balloon on giant catalogs."""
    big = '<urlset>' + ''.join(
        f'<url><loc>{ROOT}/products/p{n}</loc><image:title>T{n}</image:title></url>'
        for n in range(90)) + '</urlset>'
    _patch(monkeypatch, _get({
        ROOT: '<html/>',
        ROOT + '/robots.txt': 'Sitemap: ' + ROOT + '/sitemap_products_1.xml\n',
        ROOT + '/sitemap_products_1.xml': big,
    }))
    res = osint_shop_map(ROOT)
    assert len(res['titles']) == 80 and res['products'] == 90


# ————— SKUs —————

def test_models_counts_tokens_sorted_by_hits():
    """An SKU is 3–6 digits (optional tail); counted by descending hits."""
    res = osint_shop_models(['Ariete 156 Da V', 'Ariete 156 Compact',
                             'Filicori 14960-051', 'trinkets 12 pcs', 'long 1234567 id'])
    assert res['count'] == 2
    assert res['tokens']['156'] == 2 and res['tokens']['14960-051'] == 1
    assert list(res['tokens']) == ['156', '14960-051']   # by descending hits
    assert '12' not in res['tokens'] and '1234567' not in res['tokens']


def test_models_empty_input_is_zero():
    assert osint_shop_models([]) == {'tokens': {}, 'count': 0}


def _shopify_table():
    home = '<html>cdn.shopify.com/shop-sdk.js</html>'
    return {
        ROOT: home,
        ROOT + '/': home,
        ROOT + '/cart': home,
        ROOT + '/robots.txt': ROBOTS,
        ROOT + '/sitemap.xml': INDEX,
        ROOT + '/sitemap_products_1.xml': PRODUCTS_1,
        ROOT + '/sitemap_products_2.xml': PRODUCTS_2,
        ROOT + '/sitemap_collections_1.xml': COLLECTIONS,
    }


# ————— stand-ins —————


def _get(table, always=None):
    calls = []

    def fake(url, headers=None, follow_redirects=False, timeout=None, **_):
        calls.append({'url': url})
        if always:
            raise always
        item = table[url]
        if isinstance(item, Exception):
            raise item
        return _Resp(item)

    fake.calls = calls
    return fake


class _Resp:
    def __init__(self, text):
        self.text = text


def _patch(monkeypatch, get):
    monkeypatch.setattr(shop.httpx, 'get', get)
