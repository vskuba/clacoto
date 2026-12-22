"""Tests for `osint_flavor` — offline: the response-flavor class on a fake httpx.

Checked are URL and utm-probe assembly, the class table (ghost/congrat/shop/
land/page and an empty 404), splitting network errors into nx/dns/down, and
sweep order.
"""
import httpx
import pytest

import clacoto_tools.osint_.osint_flavor as flavor
from clacoto_tools.osint_.osint_flavor import osint_flavor_probe, osint_flavor_sweep


# ————— request and classes —————

def test_url_built_and_utm_probe_sent(monkeypatch):
    """A bare name → `http://name/`; the utm probe and a proper UA in headers."""
    get = _get(_Resp())
    _patch(monkeypatch, get)
    osint_flavor_probe('auebox.shop')
    call = get.calls[0]
    assert call['url'] == 'http://auebox.shop/'
    assert call['params'] == {'utm_source': 'probe', 'utm_medium': 'probe'}
    assert 'User-Agent' in call['headers']

    get2 = _get(_Resp())
    _patch(monkeypatch, get2)
    osint_flavor_probe('https://auebox.shop:8443/', utm=False)
    assert get2.calls[0]['url'] == 'https://auebox.shop:8443/'
    assert get2.calls[0]['params'] is None


def test_class_by_markers(monkeypatch):
    """Each class marker is recognized in the lowercased body."""
    for body, cls in (('Domain not configured on this server', 'ghost'),
                      ('Домен не привязан к хостингу', 'ghost'),
                      ('Поздравляем! Сайт создан на конвейере', 'congrat'),
                      ('магазин наOkayCMS, корззина пуста', 'shop'),
                      ('<FORM action="/lead" method="post">', 'land'),
                      ('plain storefront without additives', 'page')):
        _patch(monkeypatch, _get(_Resp(body=body)))
        assert osint_flavor_probe('x.shop')['class'] == cls, body


def test_shop_and_land_need_200(monkeypatch):
    """Shop/landing only on 200; the same text on a 404 stays `page`."""
    _patch(monkeypatch, _get(_Resp(body='корзина OpenCart', status=404)))
    assert osint_flavor_probe('x.shop')['class'] == 'page'


def test_empty_404_is_ghost(monkeypatch):
    """An empty 404 is the hoster's stub (`ghost`), a non-empty one — `page` (see above)."""
    _patch(monkeypatch, _get(_Resp(body='   ', status=404)))
    assert osint_flavor_probe('x.shop')['class'] == 'ghost'


def test_response_fields_recorded(monkeypatch):
    """Code, body size, the address after redirects and utm cookie names — in the probe answer."""
    _patch(monkeypatch, _get(_Resp(body='x' * 7, cookies=('utm_source', 'sid'),
                                   url='http://cdn.auebox.shop/')))
    res = osint_flavor_probe('auebox.shop')
    assert res['ok'] and res['error'] == ''
    assert res['code'] == 200 and res['size'] == 7
    assert res['ip'] == 'http://cdn.auebox.shop/'
    assert res['cookies'] == ['utm_source', 'sid']


# ————— network errors —————

def test_dns_nx_goes_to_nx(monkeypatch):
    """NXDOMAIN (`nodename…`) — class `nx`."""
    _patch(monkeypatch, _get(httpx.ConnectError('[-2] nodename nor servname provided')))
    res = osint_flavor_probe('gone.shop')
    assert not res['ok'] and res['class'] == 'nx' and res['error'] == 'ConnectError'


def test_timeout_is_down(monkeypatch):
    """A timeout — `down`."""
    _patch(monkeypatch, _get(httpx.ReadTimeout('timed out')))
    assert osint_flavor_probe('x.shop')['class'] == 'down'


def test_refused_port_is_down_not_dns(monkeypatch):
    """A closed port (`connection refused`) is `down`, not a DNS problem."""
    _patch(monkeypatch, _get(httpx.ConnectError('[Errno 111] Connection refused')))
    res = osint_flavor_probe('x.shop')
    assert not res['ok'] and res['class'] == 'down'


# ————— batch —————

def test_sweep_keeps_order_and_wraps_string(monkeypatch):
    """Sweep: the order as in names, a row — like a single element."""
    seen = []

    def fake_probe(name, *, utm, timeout):
        seen.append(name)
        return {'name': name, 'code': 0}

    monkeypatch.setattr(flavor, 'osint_flavor_probe', fake_probe)
    assert [r['name'] for r in osint_flavor_sweep(['b.shop', 'a.shop'])] == ['b.shop', 'a.shop']
    assert [r['name'] for r in osint_flavor_sweep('solo.shop')] == ['solo.shop']


# ————— stand-ins —————


class _Resp:
    class _Ck:
        def __init__(self, name):
            self.name = name

    def __init__(self, body='pure page', status=200, cookies=(), url='http://x/'):
        self.text, self.status_code, self.url = body, status, url
        self.cookies = [_Resp._Ck(c) for c in cookies]


def _get(*replies):
    calls, seq = [], list(replies)

    def fake(url, params=None, timeout=None, follow_redirects=False,
             headers=None, **_):
        calls.append({'url': url, 'params': params, 'headers': headers or {}})
        item = seq.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    fake.calls = calls
    return fake


def _patch(monkeypatch, get):
    monkeypatch.setattr(flavor.httpx, 'get', get)
