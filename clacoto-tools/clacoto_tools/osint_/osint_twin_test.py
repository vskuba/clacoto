"""Tests for `osint_twin` — offline: probe layers and twin clustering.

DNS (net_who_dns) and httpx.Client are stand-ins; checked are host cutting,
/24 from the A record, layer hashing rules (200 vs garbage, the 404 body),
signatures from markup (in scripts under deep) and union-find in
`osint_twin_group`.
"""
import hashlib

import httpx
import pytest

import clacoto_tools.osint_.osint_twin as twin
from clacoto_tools.osint_.osint_twin import (_get, _scripts, _sha, osint_twin_group,
                               osint_twin_probe, OSINT_TWIN_404)


# ————— small stuff —————

def test_sha_empty_and_prefix():
    """Empty — empty; otherwise — the first 12 sha1 characters."""
    assert _sha(b'') == ''
    assert _sha(b'abc') == hashlib.sha1(b'abc').hexdigest()[:12]


def test_get_falls_back_to_http_and_reports_failure():
    """https failed — the same address over http; both failed — (None, b'')."""
    calls = []
    client = _Client({
        'https://h.example/robots.txt': httpx.ConnectError('tls down'),
        'http://h.example/robots.txt': (200, b'User-agent: *'),
    }, calls)
    assert _get(client, 'https://h.example/robots.txt') == (200, b'User-agent: *')
    assert calls == ['https://h.example/robots.txt', 'http://h.example/robots.txt']

    client = _Client({}, calls)
    assert _get(client, 'https://dead.example/') == (None, b'')


def test_scripts_same_host_only_dedup_and_limit():
    """Only same-host scripts are taken, deduped, cut at limit."""
    html = b'''<script src="/a.js"></script><script src="/a.js"></script>
        <script src="sub/b.js"></script>
        <script src="https://cdn.io/c.js"></script>'''
    got = _scripts(html, 'https://h.example')
    assert got == ['https://h.example/a.js', 'https://h.example/sub/b.js']
    many = b''.join(b'<script src="/s%d.js"></script>' % i for i in range(9))
    assert len(_scripts(many, 'https://h.example', limit=6)) == 6


def table_key_host(table):
    return next(iter(table)).removeprefix('https://').split('/')[0]


def test_probe_layers_and_net_slice(monkeypatch):
    """The host is cut from the url; /24 from the A record; layers hash by their own rules."""
    res = _run_probe(monkeypatch, _probe_table(
        home=b'<footer>Created by Studio X</footer>'))
    assert res['target'] == 'a.example' and res['error'] == ''
    assert res['ip'] == '198.51.100.4' and res['net'] == '198.51.100.0/24'
    assert res['robots'] == _sha(b'User-agent: *')
    assert res['favicon'] == _sha(b'ICON')
    assert res['notfound'] == _sha(b'404 page')     # a 404 is no reason to stay silent
    assert res['marks'] == ['created by studio x']
    assert res['footer'] == _sha(b'created by studio x')
    assert res['ok']


def test_probe_blank_and_missing_layers_stay_empty(monkeypatch):
    """Empty bodies and 404 layers — empty hashes; ok rides on a live layer."""
    res = _run_probe(monkeypatch, _probe_table(robots=(200, b'   '),
                                               favicon=(404, b'nope'),
                                               nf=(None, b''),
                                               home=b'<html>body</html>'))
    assert res['robots'] == '' and res['favicon'] == '' and res['notfound'] == ''
    assert res['footer'] == '' and res['ok']          # the ip is there


def test_probe_dns_failure_does_not_stop_layers(monkeypatch):
    """DoH failed — a `dns: …` error in the row, but the byte layers are taken, ok=True."""
    res = _run_probe(monkeypatch, _probe_table(), dns='fail')
    assert res['error'] == 'dns: doh down' and res['ip'] == '' and res['net'] == ''
    assert res['robots'] == _sha(b'User-agent: *') and res['ok']


def test_probe_deep_pulls_footer_from_host_script(monkeypatch):
    """SPA: the footer is not in the html but in a same-host script — deep pulls it out."""
    home = b'<html><script src="/app.js"></script></html>'
    table = _probe_table(home=home,
                         **{'https://a.example/app.js':
                            (200, '/* © Studio Y */'.encode('utf-8'))})
    res = _run_probe(monkeypatch, table, deep=True)
    assert any(m.startswith('© studio y') for m in res['marks']) and res['footer']

    assert _run_probe(monkeypatch, table, deep=False)['marks'] == []


def test_group_unions_chains_and_lists_shares(monkeypatch):
    """A matches B on robots, B matches C on favicon -> one cluster of three; solo hashes dropped from shares."""
    table = _fake_table(
        a={'robots': 'R'},
        b={'robots': 'R', 'favicon': 'F'},
        c={'favicon': 'F'},
        d={'footer': 'ONLY-D'},
    )
    monkeypatch.setattr(twin, 'osint_twin_probe', table)
    res = osint_twin_group(['a', 'b', 'c', 'd'])
    assert res['ok'] and len(res['probes']) == 4
    assert res['shares'] == {'net': {}, 'robots': {'R': ['a', 'b']},
                             'favicon': {'F': ['b', 'c']}, 'notfound': {}, 'footer': {}}
    assert res['clusters'] == [{'members': ['a', 'b', 'c'],
                                'via': {'robots': 'R', 'favicon': 'F'}}]


def test_group_clusters_sorted_big_first_and_string_input(monkeypatch):
    """The bigger cluster first; a lone row — a probe with no clusters."""
    table = _fake_table(
        w1={'robots': 'W'}, w2={'robots': 'W'},
        x1={'net': 'X'}, x2={'net': 'X'}, x3={'net': 'X'},
    )
    monkeypatch.setattr(twin, 'osint_twin_probe', table)
    res = osint_twin_group(['w1', 'w2', 'x1', 'x2', 'x3'])
    assert [len(c['members']) for c in res['clusters']] == [3, 2]

    solo = _fake_table(solo={'robots': 'Z'})
    monkeypatch.setattr(twin, 'osint_twin_probe', solo)
    res = osint_twin_group('solo')
    assert res['probes'][0]['target'] == 'solo' and res['clusters'] == []


def test_group_failed_probe_stays_out_of_clusters(monkeypatch):
    """A not-ok probe never enters union-find: the batch neither crashes nor glues on it."""
    def fake(target, *, timeout, deep):
        # the live probe has one layer, the dead one nothing (same as in probe: a layer ⇒ ok)
        return {'ok': target == 'alive', 'target': target, 'ip': '', 'net': '',
                'robots': 'R' if target == 'alive' else '', 'favicon': '',
                'notfound': '', 'footer': '', 'marks': [], 'error': ''}

    monkeypatch.setattr(twin, 'osint_twin_probe', fake)
    res = osint_twin_group(['alive', 'dead'])
    assert res['shares']['robots'] == {}     # a hash of one is not shared
    assert res['clusters'] == []


# ————— probing one site —————

def _probe_table(host='a.example', home=b'<p>clean</p>', robots=(200, b'User-agent: *'),
                 favicon=(200, b'ICON'), nf=(404, b'404 page'), **extra):
    return {
        f'https://{host}/': (200, home),
        f'https://{host}/robots.txt': robots,
        f'https://{host}/favicon.ico': favicon,
        f'https://{host}' + OSINT_TWIN_404: nf,
        **extra,
    }


def _run_probe(monkeypatch, table, dns=('198.51.100.4',), deep=False, target=None):
    async def fake_dns(domain, types=('A',)):
        if dns == 'fail':
            raise RuntimeError('doh down')
        return {'ok': True, 'domain': domain, 'records': {'A': list(dns)}}

    monkeypatch.setattr(twin, 'net_who_dns', fake_dns)
    monkeypatch.setattr(twin.httpx, 'Client', lambda **_: _Client(table, []))
    return osint_twin_probe(target or f'https://{table_key_host(table)}/x', deep=deep)


# ————— clustering —————

def _fake_table(**layers):
    """Fake probes: target -> layers; the rest defaults to empty/ok."""
    def fake(target, *, timeout, deep):
        return {'ok': True, 'target': target, 'ip': '', 'net': '', 'robots': '',
                'favicon': '', 'notfound': '', 'footer': '', 'marks': [], 'error': '',
                **layers[target]}
    return fake


# ————— stand-ins —————


class _Client:
    """A fake httpx.Client: a url table -> (status, bytes) | an exception; anything else — ConnectError."""

    def __init__(self, table, calls):
        self.table, self.calls = table, calls

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, **_):
        self.calls.append(url)
        item = self.table.get(url, httpx.ConnectError('no route'))
        if isinstance(item, Exception):
            raise item
        code, body = item
        if code is None:
            raise httpx.ConnectError('down')
        return _Resp(code, body)


class _Resp:
    def __init__(self, status_code, content):
        self.status_code, self.content = status_code, content
