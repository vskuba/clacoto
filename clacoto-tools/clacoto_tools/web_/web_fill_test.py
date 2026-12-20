"""Tests of the storefront fill `web_fill`: item keys, digest, movements — offline.

MySQL is substituted with a kukl transaction (an async CM with a queue of answers), the
`logger` journals are muted. What is compared are the decisions: what counts as
new/moved/gone, how the key is normalized, why the digest does not depend on the order.
"""
import asyncio
from datetime import date, datetime

import pytest

from clacoto_tools.web_ import web_fill


# ————— the item key —————

def test_item_id_normalizes_url_but_keeps_plain_id():
    """The key: scheme/www/case/slash/query — to the trash; a plain id — do not touch."""
    assert web_fill.web_fill_item_id('https://WWW.Shop.com/a/b/?utm=x#f') == 'shop.com/a/b'
    assert web_fill.web_fill_item_id('shop.com/a/b/') == 'shop.com/a/b'
    assert web_fill.web_fill_item_id('SKU-000123') == 'SKU-000123'


# ————— note: the movements —————

def test_note_rejects_empty_name_and_faceless_item(monkeypatch):
    """An empty name — nothing to lay it under; an item without url/id — the same refusal."""
    _patch(monkeypatch, _DB([]))
    with pytest.raises(ValueError, match='an empty name'):
        asyncio.run(web_fill.web_fill_note('', [('x', None, None)]))
    with pytest.raises(ValueError, match='neither url nor id'):
        asyncio.run(web_fill.web_fill_note('shop', [('   ', None, None)]))


def test_note_first_snapshot_counts_all_as_new(monkeypatch):
    """There is no memory — the whole slice is new; the log row with its digest is in place."""
    db = _patch(monkeypatch, _DB([[]]))
    res = asyncio.run(web_fill.web_fill_note('shop', [('a', 10, 1), ('b', 20, 0)],
                                            when=datetime(2026, 1, 10, 12)))
    assert res['n'] == 2 and res['new'] == 2 and res['changed'] == 0 and res['gone'] == 0
    assert db.log_row()[7] == res['digest']


def test_note_price_cents_kills_float_noise(monkeypatch):
    """1999.9999999 and 2000.0000001 — one price: comparison in whole hundredths."""
    mem = [{'item_id': 'a', 'price': 200000, 'in_stock': 1, 'first_seen': date(2026, 1, 1)}]
    db = _patch(monkeypatch, _DB([mem]))
    res = asyncio.run(web_fill.web_fill_note('shop', [('a', 1999.9999999, True)],
                                            when=datetime(2026, 1, 10)))
    assert res['changed'] == 0
    # and a real price move — is noticed
    db2 = _patch(monkeypatch, _DB([mem]))
    res = asyncio.run(web_fill.web_fill_note('shop', [('a', 2000.01, True)],
                                            when=datetime(2026, 1, 10)))
    assert res['changed'] == 1


def test_note_gone_only_for_whole_and_not_future(monkeypatch):
    """Gone: only a full slice, and only those first seen not in the future."""
    mem = [{'item_id': 'x', 'price': 1, 'in_stock': 1, 'first_seen': date(2026, 1, 1)},
           {'item_id': 'y', 'price': 1, 'in_stock': 1, 'first_seen': date(2026, 2, 1)}]
    _patch(monkeypatch, _DB([mem]))
    res = asyncio.run(web_fill.web_fill_note('shop', [], when=datetime(2026, 1, 10)))
    assert res['gone'] == 1           # y will be seen later — that is not a loss
    _patch(monkeypatch, _DB([mem]))
    res = asyncio.run(web_fill.web_fill_note('shop', [], whole=False,
                                            when=datetime(2026, 1, 10)))
    assert res['gone'] == 0           # a partial slice does not count losses


def test_note_dict_items_and_explicit_ids_skip_url_normalization(monkeypatch):
    """An id set by hand — not normalized; a url without an id — goes through the key."""
    db = _patch(monkeypatch, _DB([]))
    asyncio.run(web_fill.web_fill_note('shop', [
        {'id': 'a/b?c', 'price': 1},
        {'url': 'https://Shop.com/p/1?utm=9', 'price': 2, 'in_stock': None}],
        when=datetime(2026, 1, 10)))
    keys = {row[1] for row in db.many[0][1]}
    assert keys == {'a/b?c', 'shop.com/p/1'}


def test_digest_ignores_order_but_feels_price_move(monkeypatch):
    """digest: the issuing order does not matter, a price or stock move — another trace."""
    _patch(monkeypatch, _DB([]))
    when = datetime(2026, 1, 10)
    r1 = asyncio.run(web_fill.web_fill_note('s', [('b', 2, 1), ('a', 1, 0)], when=when))
    r2 = asyncio.run(web_fill.web_fill_note('s', [('a', 1, 0), ('b', 2, 1)], when=when))
    r3 = asyncio.run(web_fill.web_fill_note('s', [('a', 1, 1), ('b', 2, 1)], when=when))
    assert r1['digest'] == r2['digest'] != r3['digest']


# ————— report: the verdict —————

def test_report_empty_when_no_slices(monkeypatch):
    """Not a single slice over the window — status empty, the catalog is visible."""
    db = _patch(monkeypatch, _DB([{'n': 40, 'new_day': 2}, {'n': 0}]))
    res = asyncio.run(web_fill.web_fill_report('s'))
    assert res['status'] == 'empty' and res['n_items'] == 40 and res['new_day'] == 2


def test_report_recent_move_is_live_whole_days_only(monkeypatch):
    """A move 10 minutes ago — live, since_move 0 (not −1 from .days on a negative remainder)."""
    recent = datetime.now()
    db = _patch(monkeypatch, _DB(
        [{'n': 5, 'new_day': 0},
         {'n': 3, 'first_at': recent, 'last_at': recent, 'new': 1,
          'changed': 2, 'gone': 0, 'moved_at': recent}]))
    res = asyncio.run(web_fill.web_fill_report('s'))
    assert res['status'] == 'live' and res['since_move'] == 0
    assert res['changed'] == 2 and res['notes'] == 3


def test_report_long_silence_is_frozen(monkeypatch):
    """A movement 20 days ago — the warehouse is frozen; no movement at all — also frozen."""
    old = datetime.now()
    for moved, want in ((None, 'frozen'), (old, 'live')):
        db = _patch(monkeypatch, _DB(
            [{'n': 1, 'new_day': 0},
             {'n': 1, 'first_at': old, 'last_at': old, 'new': 0,
              'changed': 0, 'gone': 0, 'moved_at': None if moved is None
              else moved}]))
        res = asyncio.run(web_fill.web_fill_report('s'))
        assert res['status'] == want, moved
    db = _patch(monkeypatch, _DB(
        [{'n': 1, 'new_day': 0},
         {'n': 1, 'first_at': old, 'last_at': old, 'new': 0, 'changed': 0,
          'gone': 0, 'moved_at': None}]))
    assert asyncio.run(web_fill.web_fill_report('s'))['since_move'] is None


def test_report_frozen_by_threshold(monkeypatch):
    """20 days of silence — past the WEB_FILL_FROZEN_DAYS threshold: status frozen, days counted."""
    from datetime import timedelta
    moved_at = datetime.now() - timedelta(days=20)
    db = _patch(monkeypatch, _DB(
        [{'n': 1, 'new_day': 0},
         {'n': 1, 'first_at': moved_at, 'last_at': moved_at, 'new': 0,
          'changed': 1, 'gone': 0, 'moved_at': moved_at}]))
    res = asyncio.run(web_fill.web_fill_report('s'))
    assert res['since_move'] == 20 and res['status'] == 'frozen'


# ————— days: day by day —————

def test_days_rows_cast_types_and_keep_order(monkeypatch):
    """Days as they come from the DB: None-sums → 0, dates — strings, the order untouched."""
    db = _patch(monkeypatch, _DB([[
        {'day': date(2026, 1, 9), 'notes': 2, 'views': 10, 'new': 1,
         'changed': None, 'gone': None},
        {'day': date(2026, 1, 8), 'notes': 1, 'views': None, 'new': None,
         'changed': 3, 'gone': 4}]]))
    res = asyncio.run(web_fill.web_fill_days('s'))
    assert res['rows'][0] == {'day': '2026-01-09', 'notes': 2, 'views': 10,
                              'new': 1, 'changed': 0, 'gone': 0}
    assert res['rows'][1] == {'day': '2026-01-08', 'notes': 1, 'views': 0,
                              'new': 0, 'changed': 3, 'gone': 4}


class _DB:
    """A kukl DB: execute records the query, fetchall/fetchone yield scripted rows."""

    def __init__(self, results):
        self.results = list(results)
        self.executed, self.many = [], []
        self._res = None

    async def execute(self, sql, params=()):
        self.executed.append((sql, params))
        self._res = self.results.pop(0) if self.results else None

    async def executemany(self, sql, rows):
        self.many.append((sql, list(rows)))

    async def fetchall(self):
        return self._res

    async def fetchone(self):
        return self._res

    def log_row(self):
        """The parameters of the last insert into web_fill_log."""
        for sql, params in reversed(self.executed):
            if 'INSERT INTO `web_fill_log`' in sql:
                return params
        raise AssertionError('the log was not written')


class _Ctx:
    def __init__(self, db):
        self.db = db

    async def __aenter__(self):
        return self.db

    async def __aexit__(self, *a):
        return False


def _patch(monkeypatch, db):
    monkeypatch.setattr(web_fill, 'mysql_get_db_async', lambda: _Ctx(db))
    monkeypatch.setattr(web_fill, 'logger_info', lambda *a, **kw: None)
    return db
