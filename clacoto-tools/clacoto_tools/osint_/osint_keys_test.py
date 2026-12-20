"""Tests for `osint_keys` — offline: the key hunt on a fake httpx.

Checked are the `OSINT_KEYS` registry masks (the value from the first
non-empty group), dedup, deep mode (walking external `<script src>` with a
limit and urljoin), network errors, and row assembly in sweep.
"""
import httpx
import pytest

import clacoto_tools.osint_.osint_keys as keys
from clacoto_tools.osint_.osint_keys import osint_keys_harvest, osint_keys_sweep

SITEKEY_A = '6Lc' + 'A' * 21          # ≥20 chars of [A-Za-z0-9_-]
SITEKEY_B = '6Lc' + 'B' * 21
GOOGLE_KEY = 'AIza' + 'a' * 35        # exactly 35 after AIza

PAGE = f'''<html><head>
<script src="https://www.google.com/recaptcha/api.js?render={SITEKEY_A}"></script>
</head><body>
<div data-sitekey="{SITEKEY_B}"></div>
<iframe src="https://maps.googleapis.com/maps/js?key={GOOGLE_KEY}"></iframe>
<script>dataLayer GTM-AB12CD push</script>
<script src="https://www.googletagmanager.com/gtag/js?id=G-ABC12345"></script>
<script>ga('create', 'UA-12345678-9');</script>
<script>fbq('init', '123456789012');</script>
<script>clarity('set', 'ab12cd34');</script>
<script src="https://static.hotjar.com/20/123456.js"></script>
<form action="https://forms.tilda.cc/forms/ab12cd-34ef56/submit"></form>
<script src="https://payment.privatbank.ua/p2ui/"></script>
<script>var shopId = "shop_42.ua";</script>
<script src="https://mc.yandex.ru/metrika/watch.js"></script>
<script>ttq.load("TT123456")</script>
</body></html>'''


# ————— masks and parsing —————

def test_harvest_finds_each_kind_with_its_value(monkeypatch):
    """Every registry mask pulls its value out of page markup."""
    _patch(monkeypatch, _get({'https://shop.example/cart': _Resp(PAGE)}))
    res = osint_keys_harvest('https://shop.example/cart')
    assert res['ok'] and res['error'] == ''
    found = res['found']
    assert set(found['recaptcha']) == {SITEKEY_A, SITEKEY_B}
    assert found['maps'] == [GOOGLE_KEY]
    assert found['gtm'] == ['GTM-AB12CD'] and found['ga4'] == ['G-ABC12345']
    assert found['ua'] == ['UA-12345678-9']
    assert found['fb_pixel'] == ['123456789012'] and found['clarity'] == ['ab12cd34']
    assert found['hotjar'] == ['123456'] and found['tiktok'] == ['TT123456']
    assert found['tilda_forms'] == ['ab12cd-34ef56']
    assert found['gateway'] == ['payment.privatbank.ua']
    assert found['merchant'] == ['shop_42.ua']
    # a groupless mask makes the whole find the value
    assert found['yandex_metrica'] == ['mc.yandex.ru/metrika/watch.js']
    assert res['sources'] == [{'url': 'https://shop.example/cart',
                               'kinds': sorted(found)}]


def test_harvest_dedups_repeated_values(monkeypatch):
    """The same key in three places of a page — one record."""
    page = PAGE + f'<b>{PAGE}</b>'
    _patch(monkeypatch, _get({'https://shop.example/cart': _Resp(page)}))
    res = osint_keys_harvest('https://shop.example/cart')
    assert res['found']['gtm'] == ['GTM-AB12CD']
    assert len(res['sources']) == 1        # source — one row per page


def test_harvest_clean_page_is_not_found(monkeypatch):
    """A keyless page: ok=False, empty found, no error."""
    _patch(monkeypatch, _get({'https://plain.example/': _Resp('<html>ok</html>')}))
    res = osint_keys_harvest('https://plain.example/')
    assert not res['ok'] and res['found'] == {} and res['error'] == ''


def test_harvest_finds_hotjar_canonical_snippet(monkeypatch):
    """The standard Hotjar snippet `static.hotjar.com/c/hotjar-1234567.js?sv=6` — the id is in the finds."""
    page = '<script async src="https://static.hotjar.com/c/hotjar-1234567.js?sv=6"></script>'
    _patch(monkeypatch, _get({'https://shop.example/': _Resp(page)}))
    res = osint_keys_harvest('https://shop.example/')
    assert res['found']['hotjar'] == ['1234567']


def test_harvest_finds_sentry_canonical_dsn(monkeypatch):
    """The standard DSN `https://<key>@o123456.ingest.sentry.io/7890` — the key is in the finds."""
    page = ('<script>Cfg.DSN = "https://' + 'a1b2c3d4e5f6a7b8c9d0e1f2a3'
            '@o123456.ingest.sentry.io/7890";</script>')
    _patch(monkeypatch, _get({'https://shop.example/': _Resp(page)}))
    res = osint_keys_harvest('https://shop.example/')
    assert res['found']['sentry'] == ['a1b2c3d4e5f6a7b8c9d0e1f2a3']


# ————— deep mode —————

def test_deep_scans_scripts_resolved_from_page_url(monkeypatch):
    """Deep: external scripts (relative ones too) are walked once each,
    keys from them are recorded under the script url (urljoin of the page's final url)."""
    page = ('<html><head>'
            '<script src="/app.js"></script><script src="/app.js"></script>'
            '<script src="js/b.js"></script>'
            '<script src="https://cdn.other/z.js"></script>'
            '</head></html>')
    get = _get({
        'http://shop.example/start': _Resp(page, url='https://shop.example/cart'),
        'https://shop.example/app.js': _Resp(f'var x="{GOOGLE_KEY}"'),
        'https://shop.example/js/b.js': _Resp('GTM-SC2RIP'),
        'https://cdn.other/z.js': _Resp('empty'),
    })
    _patch(monkeypatch, get)
    res = osint_keys_harvest('http://shop.example/start', deep=True)
    assert res['found'] == {'maps': [GOOGLE_KEY], 'gtm': ['GTM-SC2RIP']}
    assert {'url': 'https://shop.example/js/b.js', 'kinds': ['gtm']} in res['sources']
    assert {'url': 'https://shop.example/app.js', 'kinds': ['maps']} in res['sources']
    # each script loads exactly once; the /app.js duplicate is never called twice
    fetched = [c['url'] for c in get.calls[1:]]
    assert fetched == ['https://shop.example/app.js', 'https://shop.example/js/b.js',
                       'https://cdn.other/z.js']


def test_deep_caps_scripts_at_registry_limit(monkeypatch):
    """More than `OSINT_KEYS_DEEP_MAX` scripts — only the first N are walked."""
    srcs = ''.join(f'<script src="/s{n}.js"></script>' for n in range(14))
    table = {'https://shop.example/': _Resp(f'<html>{srcs}</html>')}
    table |= {f'https://shop.example/s{n}.js': _Resp('') for n in range(14)}
    get = _get(table)
    _patch(monkeypatch, get)
    osint_keys_harvest('https://shop.example/', deep=True)
    # 1 page load + the deep limit
    assert len(get.calls) == 1 + keys.OSINT_KEYS_DEEP_MAX


def test_deep_unreachable_script_is_skipped(monkeypatch):
    """A script that fails on the network is skipped — the rest are still walked."""
    page = '<html><script src="/dead.js"></script><script src="/live.js"></script></html>'
    _patch(monkeypatch, _get({
        'https://shop.example/': _Resp(page),
        'https://shop.example/dead.js': httpx.ConnectError('dead'),
        'https://shop.example/live.js': _Resp('GTM-LIVE1'),
    }))
    res = osint_keys_harvest('https://shop.example/', deep=True)
    assert res['found']['gtm'] == ['GTM-LIVE1']


# ————— errors and batch —————

def test_harvest_network_error_reports_class(monkeypatch):
    """A page load failure — ok=False, empty found, the error is the class name."""
    get = _get({})
    get.always = httpx.ConnectError('unreachable')
    _patch(monkeypatch, get)
    res = osint_keys_harvest('https://gone.example/')
    assert not res['ok'] and res['found'] == {} and res['error'] == 'ConnectError'


def test_sweep_one_row_per_url(monkeypatch):
    """Sweep: one row per url, errors per row, ok — if anything was found anywhere."""
    calls = []

    def fake_harvest(url, *, deep, timeout):
        calls.append(url)
        if 'gone' in url:
            return {'url': url, 'found': {}, 'error': 'ConnectError'}
        return {'url': url, 'found': {'gtm': ['GTM-OK']}, 'error': ''}

    monkeypatch.setattr(keys, 'osint_keys_harvest', fake_harvest)
    res = osint_keys_sweep(['https://gone.example/', 'https://ok.example/'])
    assert calls == ['https://gone.example/', 'https://ok.example/']
    assert res['ok'] is True
    assert res['rows'] == [{'url': 'https://gone.example/', 'found': {}, 'error': 'ConnectError'},
                           {'url': 'https://ok.example/', 'found': {'gtm': ['GTM-OK']}, 'error': ''}]


# ————— stand-ins —————


class _Resp:
    def __init__(self, text, url=''):
        self.text, self.url = text, url


def _get(table):
    """Routing by exact url; missing from the table — KeyError (so the call was spurious)."""
    calls = []

    def fake(url, headers=None, follow_redirects=False, timeout=None, **_):
        calls.append({'url': url})
        if getattr(fake, 'always', None):
            raise fake.always
        item = table[url]
        if isinstance(item, Exception):
            raise item
        if not item.url:
            item.url = url
        return item

    fake.calls = calls
    return fake


def _patch(monkeypatch, get):
    monkeypatch.setattr(keys.httpx, 'get', get)
