"""Tests of the PTR sweep: arpa names, unfolding a CIDR into an address list, name pools — DoH is stand-in."""
import httpx

import clacoto_tools.net_.net_ptr as net_ptr
from clacoto_tools.net_.net_ptr import net_ptr_get, net_ptr_sweep


# ————— arpa names for the reverse —————

def test_arpa_v4_reverses_octets():
    """v4: octets backward + in-addr.arpa — as RFC 1035 requires."""
    assert net_ptr._net_ptr_arpa('203.0.113.23') == '23.113.0.203.in-addr.arpa'
    assert net_ptr._net_ptr_arpa('8.8.8.8') == '8.8.8.8.in-addr.arpa'


def test_arpa_v6_reverses_nibbles():
    """v6: 32 nibbles reversed + ip6.arpa — checked against the address's canonical form."""
    nibbles = list('20010db8' + '0' * 20 + '0001')          # 2001:db8::1 whole
    assert len(nibbles) == 32
    expected = '.'.join(reversed(nibbles)) + '.ip6.arpa'
    assert net_ptr._net_ptr_arpa('2001:db8::1') == expected


# ————— unfolding addresses and CIDRs —————

def test_expand_dedups_plain_addresses_keeps_order():
    """Bare addresses: the order of targets, repeats and empty lines — off the list."""
    assert net_ptr._net_ptr_expand(['203.0.113.1', '', '203.0.113.2', '203.0.113.1'], 4096) == \
        ['203.0.113.1', '203.0.113.2']
    assert net_ptr._net_ptr_expand('203.0.113.9', 4096) == ['203.0.113.9']      # a string is accepted too


def test_expand_cidr_yields_hosts_and_normalizes_host_bits():
    """CIDR: hosts only; nonzero host bits do not break it — the network is normalized."""
    assert net_ptr._net_ptr_expand(['192.168.0.0/30'], 4096) == \
        ['192.168.0.1', '192.168.0.2']
    assert net_ptr._net_ptr_expand(['10.0.0.5/30'], 4096) == ['10.0.0.5', '10.0.0.6']


def test_expand_v6_and_overlap_between_entries():
    """A v6 block — the block's hosts; an overlap of a CIDR and a bare address — without duplicates."""
    got = net_ptr._net_ptr_expand(['2001:db8::/126'], 4096)
    assert set(got) == {'2001:db8::1', '2001:db8::2', '2001:db8::3'}
    assert net_ptr._net_ptr_expand(['10.0.0.0/30', '10.0.0.1'], 4096) == \
        ['10.0.0.1', '10.0.0.2']


def test_expand_cap_limits_a_cidr():
    """cap is the ceiling from one CIDR: a slip of the finger into a /8 must not inflate the sweep."""
    got = net_ptr._net_ptr_expand(['10.0.0.0/24'], cap=3)
    assert got == ['10.0.0.1', '10.0.0.2', '10.0.0.3']


# ————— one PTR via DoH —————

def test_get_asks_ptr_by_arpa_and_strips_trailing_dot(monkeypatch):
    """The request flies to dns.google with the arpa name; the answer's trailing dot is taken off."""
    seen = {}

    def fake_get(url, params=None, timeout=None):
        seen.update(url=url, params=params)
        return _Resp({'Answer': [{'data': 'vm12.hoster.example.com.'}]})

    monkeypatch.setattr(net_ptr.httpx, 'get', fake_get)
    assert net_ptr_get('203.0.113.23') == 'vm12.hoster.example.com'
    assert seen['url'] == net_ptr.DOH
    assert seen['params'] == {'name': '23.113.0.203.in-addr.arpa', 'type': 'PTR'}


def test_get_empty_answer_means_no_reverse(monkeypatch):
    """Neither Answer nor Value — an empty string: "no reverse", not an error."""
    monkeypatch.setattr(net_ptr.httpx, 'get', lambda *a, **kw: _Resp({'Status': 3}))
    assert net_ptr_get('8.8.8.8') == ''


def test_get_network_failure_silences_to_empty(monkeypatch):
    """DoH fell over — the same empty string: the sweep does not crash on one loss."""
    def boom(*a, **kw):
        raise httpx.ConnectError('down')

    monkeypatch.setattr(net_ptr.httpx, 'get', boom)
    assert net_ptr_get('8.8.8.8') == ''


# ————— the sweep in a batch —————

def test_sweep_groups_names_into_pools_biggest_first(monkeypatch):
    """by_name — pools in descending order; map keeps the address order; the counters add up."""
    table = {'198.51.100.1': 'a.hoster.net', '198.51.100.2': 'a.hoster.net',
             '198.51.100.3': 'b.hoster.net', '198.51.100.4': '',
             '198.51.100.5': '', '198.51.100.6': 'b.hoster.net'}
    monkeypatch.setattr(net_ptr, '_net_ptr_answer',
                        lambda name, timeout: table[_first(name)])

    res = net_ptr_sweep(['198.51.100.0/29', '198.51.100.1'], workers=4)
    assert res['probed'] == 6 and res['named'] == 4       # the repeated .1 from the second targets did not double
    assert res['ok'] is True
    assert list(res['map'])[:3] == ['198.51.100.1', '198.51.100.2', '198.51.100.3']
    assert list(res['by_name']) == ['a.hoster.net', 'b.hoster.net', '']  # pools in descending order
    assert res['by_name']['a.hoster.net'] == ['198.51.100.1', '198.51.100.2']


def test_sweep_all_unnamed_is_not_ok(monkeypatch):
    """A block without a single reverse — ok False: an empty sweep is named empty."""
    monkeypatch.setattr(net_ptr, '_net_ptr_answer', lambda name, timeout: '')
    res = net_ptr_sweep('198.51.100.0/29', workers=4)
    assert res['ok'] is False and res['named'] == 0 and res['probed'] == 6


def test_cli_get_rejects_extra_targets(monkeypatch):
    """The get command takes exactly one address: extra targets are a usage error."""
    import runpy
    import sys
    import pytest

    calls = []
    monkeypatch.setattr(net_ptr.httpx, 'get',
                        lambda *a, **k: calls.append(1) or _Resp({}))
    monkeypatch.setattr(sys, 'argv', ['net_ptr', 'get', '203.0.113.1', '203.0.113.2'])

    with pytest.raises(SystemExit) as ex:
        runpy.run_path(net_ptr.__file__, run_name='__main__')

    assert ex.value.code == 2 and calls == []


# ————— stand-ins —————

class _Resp:
    """A DoH answer: json() only."""

    def __init__(self, js):
        self._js = js

    def json(self):
        return self._js


def _first(arpa_name: str) -> str:
    """From the arpa name back to the address — over the PTR table without live DNS."""
    head = arpa_name.removesuffix('.in-addr.arpa')
    if head == arpa_name:                                # v6 does not reach here, but honestly
        return arpa_name
    return '.'.join(head.split('.')[::-1])
