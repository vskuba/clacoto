"""Tests for `osint_ct` — offline: the CT-name census on a fake crt.sh.

Network and pauses are off; checked are root normalization, multi-SAN parsing,
www collapse, cutting foreign names, backoff, and one root's error staying
independent.
"""
import clacoto_tools.osint_.osint_ct as ct
from clacoto_tools.osint_.osint_ct import osint_ct_names

ERR_MARK = 'crt.sh: empty, HTML error or a root ban'


# ————— names of one root —————

def test_root_normalized_and_queried(monkeypatch):
    """The root is cleaned (`%.` from the edges, case), the request uses the `%.root` mask."""
    get = _get(_Resp(rows=[_row('live.auebox.shop')]))
    _patch(monkeypatch, get)
    res = osint_ct_names(' %.AueBox.Shop ')
    assert get.calls[0]['params']['q'] == '%.auebox.shop'
    assert res['roots']['auebox.shop']['names'] == ['live.auebox.shop']
    assert res['ok'] is True
    assert res['roots']['auebox.shop']['error'] == ''


def test_multisan_dedup_and_www_collapse(monkeypatch):
    """Multi-SAN line by line, dedup by case; `www.` collapsed into the bare name."""
    _patch(monkeypatch, _get(_Resp(rows=[
        _row('www.auebox.shop\nAUEBOX.shop\nSUB.auebox.shop\nsub.auebox.shop')])))
    res = osint_ct_names('auebox.shop')
    assert res['roots']['auebox.shop']['names'] == ['auebox.shop', 'sub.auebox.shop']


def test_keep_www_keeps_both_names(monkeypatch):
    """`keep_www=True` — `www.x` lives as its own name, not collapsed into `x`."""
    _patch(monkeypatch, _get(_Resp(rows=[_row('www.auebox.shop\nsub.auebox.shop')])))
    res = osint_ct_names('auebox.shop', keep_www=True)
    assert res['roots']['auebox.shop']['names'] == ['sub.auebox.shop', 'www.auebox.shop']


def test_foreign_names_are_dropped(monkeypatch):
    """Foreign domains (and trap domains with a foreign tail) never enter the census."""
    _patch(monkeypatch, _get(_Resp(rows=[
        _row('evil.com\nauebox.shop.attacker.net\nok.auebox.shop')])))
    res = osint_ct_names('auebox.shop')
    assert res['roots']['auebox.shop']['names'] == ['ok.auebox.shop']


def test_wildcard_junk_is_not_counted_as_name(monkeypatch):
    """Wildcard garbage (`*.deep.root`) must not become the "name" `deep.root`."""
    _patch(monkeypatch, _get(_Resp(rows=[_row('*.deep.auebox.shop\nsub.auebox.shop')])))
    res = osint_ct_names('auebox.shop')
    assert res['roots']['auebox.shop']['names'] == ['sub.auebox.shop']


# ————— batches and refusals —————

def test_broken_root_does_not_sink_the_batch(monkeypatch):
    """A ban/HTML on one root — an error in its row; other roots and the shared list live."""
    def route(url, params=None, **_):
        if params['q'] == '%.banned.shop':
            return _Resp(None, status=500)
        return _Resp(rows=[_row('a.' + params['q'].lstrip('%.%'))])
    calls = []
    get = _get(route)
    _patch(monkeypatch, get)
    _naps(monkeypatch)
    res = osint_ct_names(['ok.shop', 'banned.shop'])
    assert res['ok'] is True
    assert res['roots']['ok.shop']['error'] == ''
    assert res['roots']['banned.shop']['names'] == [] and ERR_MARK in res['roots']['banned.shop']['error']
    assert res['names'] == ['a.ok.shop']


def test_retries_backoff_and_pause_between_roots(monkeypatch):
    """Tries with exponential backoff on failure; between roots a workers_hint pause."""
    naps = _naps(monkeypatch)
    _patch(monkeypatch, _get(_Resp(rows=[], status=500),
                             _Resp(rows=[], status=500),
                             _Resp(rows=[_row('x.one.shop')]),
                             _Resp(rows=[_row('y.two.shop')])))
    res = osint_ct_names(['one.shop', 'two.shop'], attempts=3, retries_wait=6.0,
                         workers_hint=1.5)
    # first root: three tries — pauses 6 and 12; then a 1.5 pause between roots
    assert naps == [6.0, 12.0, 1.5]
    assert res['names'] == ['x.one.shop', 'y.two.shop']


def test_transient_failure_then_success_clears_error(monkeypatch):
    """The first try — empty JSON (not success yet), the second — data: no error."""
    _naps(monkeypatch)
    _patch(monkeypatch, _get(_Resp(rows=[], status=200), _Resp(rows=[_row('a.one.shop')])))
    res = osint_ct_names('one.shop')
    assert res['roots']['one.shop']['error'] == ''
    assert res['roots']['one.shop']['names'] == ['a.one.shop']


# ————— stand-ins —————


def _row(*names):
    return {'name_value': '\n'.join(names)}


class _Resp:
    def __init__(self, rows=None, status=200):
        self._rows, self.status_code = rows, status

    def json(self):
        if self._rows is None:
            raise ValueError('not JSON')
        return self._rows


def _get(*replies):
    """An answer queue (or one routing function); calls go into `.calls`."""
    calls, seq = [], list(replies)

    def fake(url, params=None, timeout=None, follow_redirects=False, **_):
        calls.append({'url': url, 'params': params or {}})
        item = seq.pop(0) if not callable(seq[0]) else seq[0](url, params)
        if isinstance(item, Exception):
            raise item
        return item

    fake.calls = calls
    return fake


def _patch(monkeypatch, get):
    monkeypatch.setattr(ct.httpx, 'get', get)


def _naps(monkeypatch):
    sleeps = []
    monkeypatch.setattr(ct.time, 'sleep', lambda s: sleeps.append(s))
    return sleeps
