"""Tests of the subdomain probe: live vs wildcard-phantom is decided by addresses, not by the fact of a record; DoH is stand-in."""
import httpx

import clacoto_tools.net_.net_sub as net_sub
from clacoto_tools.net_.net_sub import net_sub_probe


# ————— the A record of one name —————

def test_a_answers_only_addresses_skipping_cname_and_empty(monkeypatch):
    """Only type=1 with nonempty data is taken from the DoH answer: a CNAME is not an address."""
    def fake_get(url, params=None, timeout=None):
        return _Resp({'Answer': [{'type': 5, 'data': 'gap.hoster.net.'},
                                 {'type': 1, 'data': '198.51.100.4'},
                                 {'type': 1, 'data': ''}]})

    monkeypatch.setattr(net_sub.httpx, 'get', fake_get)
    assert net_sub._net_sub_a('dev.example.com', 8.0) == ['198.51.100.4']


def test_a_failure_reads_as_no_address(monkeypatch):
    """A DoH failure is an empty list: the domain stays silent, the sweep moves on."""
    def boom(*a, **kw):
        raise httpx.ConnectError('down')

    monkeypatch.setattr(net_sub.httpx, 'get', boom)
    assert net_sub._net_sub_a('dev.example.com', 8.0) == []


# ————— the verdict per domain —————

def test_wildcard_zone_reports_no_live_hosts(monkeypatch):
    """A zone with a wildcard: all probes = the apex address → wildcard True, no live ones, ok False."""
    table = {'example.com': ['203.0.113.1']} | {f'{w}.example.com': ['203.0.113.1']
                                            for w in ('dev', 'test', 'shop', 'm')}
    [row] = _probe(monkeypatch, table)['rows']
    assert row['wildcard'] is True
    assert sorted(row['phantom']) == sorted(f'{w}.example.com' for w in ('dev', 'test', 'shop', 'm'))
    assert row['live'] == []


def test_live_on_foreign_ip_inside_wildcard_zone(monkeypatch):
    """A live subdomain on top of a wild zone: the address is not the apex → into live, the phantom is seen next to it."""
    table = {'example.com': ['203.0.113.1'],
             'dev.example.com': ['203.0.113.1'],           # a phantom of the wild zone
             'shop.example.com': ['203.0.113.5'],          # a real machine
             'test.example.com': [], 'm.example.com': []}
    res = _probe(monkeypatch, table)
    [row] = res['rows']
    assert row['live'] == [{'sub': 'shop.example.com', 'a': ['203.0.113.5']}]
    assert row['phantom'] == ['dev.example.com']
    assert res['ok'] is True


def test_partial_phantoms_below_threshold_are_not_wildcard(monkeypatch):
    """One phantom out of four — too early to shout "wildcard": below the two-thirds threshold of probes."""
    table = {'example.com': ['203.0.113.1'], 'dev.example.com': ['203.0.113.1'],
             'test.example.com': [], 'shop.example.com': [], 'm.example.com': []}
    [row] = _probe(monkeypatch, table)['rows']
    assert row['wildcard'] is False and row['phantom'] == ['dev.example.com']


def test_dead_apex_pushes_resolved_sub_into_live(monkeypatch):
    """The apex has no address, the subdomain resolves — nothing to compare against, the probe goes to live."""
    table = {'example.com': [], 'dev.example.com': ['203.0.113.2'],
             'test.example.com': [], 'shop.example.com': [], 'm.example.com': []}
    [row] = _probe(monkeypatch, table)['rows']
    assert row['live'] == [{'sub': 'dev.example.com', 'a': ['203.0.113.2']}]
    assert row['wildcard'] is False and row['apex'] == []


def test_superset_of_apex_ips_is_live(monkeypatch):
    """The subdomain looks at the apex address plus a foreign one — that is no longer a pure phantom."""
    table = {'example.com': ['203.0.113.1'], 'dev.example.com': ['203.0.113.1', '203.0.113.9'],
             'test.example.com': [], 'shop.example.com': [], 'm.example.com': []}
    [row] = _probe(monkeypatch, table)['rows']
    assert [live['sub'] for live in row['live']] == ['dev.example.com']
    assert row['phantom'] == []


def test_several_domains_come_as_rows_in_order(monkeypatch):
    """Several domains — rows in the same order, ok on any live one in the fan."""
    table = {'a.com': ['203.0.113.1'], 'dev.a.com': ['203.0.113.2'],      # live on a foreign IP
             'b.com': ['203.0.113.3'], 'dev.b.com': ['203.0.113.3']}      # a phantom
    monkeypatch.setattr(net_sub, '_net_sub_a', _answers(table))
    res = net_sub_probe(['a.com', 'b.com'], words=('dev',), workers=4)

    assert [r['domain'] for r in res['rows']] == ['a.com', 'b.com']
    assert res['rows'][0]['live'] and not res['rows'][1]['live']
    assert res['ok'] is True


# ————— stand-ins —————

class _Resp:
    """A DoH answer: json() only."""

    def __init__(self, js):
        self._js = js

    def json(self):
        return self._js


def _answers(table):
    """`_net_sub_a` over a "name → addresses" table; what is absent — empty."""
    def a(name, timeout):
        return list(table.get(name, []))
    return a


def _probe(monkeypatch, table, words=('dev', 'test', 'shop', 'm')):
    """A probe of example.com with the resolver replaced."""
    monkeypatch.setattr(net_sub, '_net_sub_a', _answers(table))
    return net_sub_probe(['example.com'], words=words, workers=4)
