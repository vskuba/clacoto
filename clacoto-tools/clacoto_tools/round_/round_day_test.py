"""Tests for `round_day`: the daily quota in one range over local days. Offline.

The database is a stub that records queries and hands out `fetchone` in turn: what
matters is the shape of the query and the order of substitutions, not MySQL. The
decisions the tests check: names go into the query as text and are therefore
checked at the entrance; the date is taken once for both placeholders; the day is
a range over the plain column (otherwise the index is not taken); a failure answers
with the number the round chose, not the layer's opinion.
"""

# importing `round_` stumbles over the neighbouring `round_.py` when pytest puts
# the directory into `sys.path`; we unfold the paths the way `mysql_/mysql__test.py` does.
import sys
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — itself lays out hooks/, scripts/ and src/ on the path

import asyncio

import pytest

import clacoto.round_.round_day as mod


# ————— input: names and filter —————


def test_empty_where_rejected_before_any_query(monkeypatch):
    """A quota without a filter would count the whole installation; we do not even go to the database."""
    db = _wire(monkeypatch)

    with pytest.raises(ValueError, match='`where` is required'):
        _count('invites', {}, date_column='sent_at', db=db)

    assert db.created == 0


def test_bad_names_rejected_before_any_query(monkeypatch):
    """Names go into the query as text — foreign text is cut off at the entrance."""
    db = _wire(monkeypatch)
    good = {'site': 'a'}

    with pytest.raises(ValueError, match='bad name'):
        _count('invites; DROP TABLE users', good, date_column='sent_at', db=db)
    with pytest.raises(ValueError, match='bad name'):
        _count('invites', good, date_column='sent_at` + 1', db=db)
    with pytest.raises(ValueError, match='bad name'):
        _count('invites', {'site` = 1 OR 1': 'a'}, date_column='sent_at', db=db)

    assert db.created == 0                          # not a single touch of the database


def test_digits_and_underscored_names_pass(monkeypatch):
    """The regex is shared with `sql_build`: letters, digits, underscore — fine."""
    db = _wire(monkeypatch, rows=[{'d': '2026-12-05'}, {'n': 1}])

    assert _count('mail_log2', {'site_id': 7}, date_column='dt_sent', db=db) == 1


# ————— query shape —————


def test_today_asked_once_and_reused_both_holes(monkeypatch):
    """`NOW()` in two places would disagree at the day boundary: the date is asked once."""
    db = _wire(monkeypatch, rows=[{'d': '2026-12-05'}, {'n': 3}])

    _count('invites', {'site': 'a'}, date_column='sent_at', offset_hours=3, db=db)

    assert len(db.queries) == 2
    today_first = db.queries[0][1]                  # (hours,) for the date query
    assert today_first == (3,)
    second = db.queries[1][1]
    assert second.count('2026-12-05') == 2          # the same value in both holes


def test_local_day_is_range_on_plain_column(monkeypatch):
    """A range over the plain column: an expression over a column does not take the index."""
    db = _wire(monkeypatch, rows=[{'d': '2026-12-05'}, {'n': 0}])

    _count('invites', {'site': 'a'}, date_column='sent_at', offset_hours=3, db=db)

    query = db.queries[1][0]
    assert '`sent_at` >= TIMESTAMP(%s) - INTERVAL %s HOUR' in query
    assert '`sent_at` < TIMESTAMP(%s) + INTERVAL 1 DAY' in query
    assert 'DATE(`sent_at`)' not in query           # only in DATE(NOW()…)


def test_day_window_shifted_by_offset_in_params(monkeypatch):
    """Local day `[today, today+1)` = server days shifted by the offset."""
    db = _wire(monkeypatch, rows=[{'d': '2026-12-05'}, {'n': 0}])

    _count('invites', {'site': 'a'}, date_column='sent_at', offset_hours='+3', db=db)

    assert db.queries[1][1] == ('a', '2026-12-05', 3, '2026-12-05', 3)


def test_where_tails_in_dict_order_values_as_params(monkeypatch):
    """The filter — an `AND` tail in dict order, values strictly by substitution."""
    db = _wire(monkeypatch, rows=[{'d': '2026-12-05'}, {'n': 0}])

    _count('invites', {'site': 'a', 'kind': 'b' * 40}, date_column='sent_at', db=db)

    query, params = db.queries[1]
    assert 'WHERE `site` = %s AND `kind` = %s' in query
    assert params[:2] == ('a', 'b' * 40)
    assert 'bbbb' not in query                     # the value is not in the query text


# ————— answer —————


def test_count_returns_int_of_number(monkeypatch):
    """The driver returned a string — the answer is still a number."""
    db = _wire(monkeypatch, rows=[{'d': '2026-12-05'}, {'n': '7'}])

    assert _count('invites', {'site': 'a'}, date_column='sent_at', db=db) == 7


def test_missing_answer_counts_zero(monkeypatch):
    """No row, no field, no value — zero everywhere, not `None` and no fall."""
    for row in (None, {}, {'n': None}):
        db = _wire(monkeypatch, rows=[{'d': '2026-12-05'}, row])

        assert _count('invites', {'site': 'a'}, date_column='sent_at', db=db) == 0


def test_no_date_row_still_counts_on_none_today(monkeypatch):
    """The date query is empty — the holes are empty, but that is the database's call, not the layer's; the count does not fall."""
    db = _wire(monkeypatch, rows=[None, {'n': 0}])

    assert _count('invites', {'site': 'a'}, date_column='sent_at', db=db) == 0
    assert db.queries[1][1] == ('a', None, 0, None, 0)


# ————— failure: the round decides —————


def test_query_failure_returns_unknown_chosen_by_caller(monkeypatch):
    """The query fell — the answer is the caller's `unknown`: zero or a ceiling, but not the layer's opinion."""
    logs = []
    db = _wire(monkeypatch, fail=RuntimeError('db fell'), logs=logs)

    assert _count('invites', {'site': 'a'}, date_column='sent_at', db=db) == 0
    assert _count('invites', {'site': 'a'}, date_column='sent_at',
                  unknown=10 ** 6, what='letters', db=db) == 10 ** 6

    assert logs[-1].startswith('[round] day count letters could not be asked')


def test_connection_failure_is_unknown_too(monkeypatch):
    """The connection itself did not open — the same pair of decisions, the walk does not drop."""
    _wire(monkeypatch, fail_connect=True)

    assert _count('invites', {'site': 'a'}, date_column='sent_at') == 0
    assert _count('invites', {'site': 'a'}, date_column='sent_at',
                  unknown=10 ** 6) == 10 ** 6


# ————— stubs —————


class _Db:
    """Fake database: records queries, hands out `fetchone` in turn, can fall."""

    def __init__(self, rows=(), fail=None):
        self.rows, self.fail = list(rows), fail
        self.queries = []

    async def execute(self, query, params=None):
        if self.fail:
            raise self.fail
        self.queries.append((query, params))

    async def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def _wire(monkeypatch, rows=(), fail=None, fail_connect=False, logs=None):
    """Database behind a factory (like `mysql_get_db_async`), failure log — into a list."""

    class _Factory:
        def __init__(self):
            self.created = 0
            self.db = _Db(rows, fail)

        def __call__(self):
            self.created += 1
            if fail_connect:
                raise ConnectionError('connect did not come up')
            return self.db

        @property
        def queries(self):
            return self.db.queries

    factory = _Factory()
    sink = [] if logs is None else logs
    monkeypatch.setattr(mod, 'mysql_get_db_async', factory)
    monkeypatch.setattr(mod, 'logger_info', lambda msg, **kw: sink.append(msg))
    return factory


def _count(table, where, *, db=None, **kw):
    """The test needs `db` only so the hit counter is at hand; the query goes through the factory."""
    return asyncio.run(mod.round_day_count(table, where, **kw))