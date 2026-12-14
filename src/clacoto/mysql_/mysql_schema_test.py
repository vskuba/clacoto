"""`mysql_schema_test`: reconnaissance of the local schema — the connection is substituted, parsing by result.

Offline strategy: `mysql_get_db_async` is the only door into the database; we substitute it
with a fake context manager holding a queue of answers. The mask into `LIKE`, the "no such
table" wrapper and the dict shape are the module's whole logic, and we check it.
"""
import asyncio
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.mysql_.mysql_schema as mod


# ————— tables —————


def test_tables_mask_becomes_like_pattern():
    db = _Db(many=[[{'table_name': 'orders', 'rows_est': 12, 'comment': 'orders'}]])

    got = _with(db, mod.mysql_schema_tables, 'order*')

    assert got == [{'table': 'orders', 'rows': 12, 'comment': 'orders'}]
    # the shell star mask lives only in the arguments; in the text there is a parameter
    assert db.calls[0][1] == ('order%',)
    assert 'LIKE %s' in db.calls[0][0] and 'DATABASE()' in db.calls[0][0]


def test_tables_nulls_become_zero_and_empty():
    db = _Db(many=[[{'table_name': 't', 'rows_est': None, 'comment': None}]])

    assert _with(db, mod.mysql_schema_tables) == \
        [{'table': 't', 'rows': 0, 'comment': ''}]


def test_tables_empty_answer_is_empty_list():
    db = _Db(many=[None])                       # fetchall returned None, not []

    assert _with(db, mod.mysql_schema_tables) == []


# ————— columns —————


def test_columns_shape_and_nullable_flag():
    db = _Db(one=[{'1': 1}],                          # the existence check
             many=[[{'name': 'id', 'type': 'int', 'nullable': 'NO', 'kv': 'PRI',
                     'comment': None},
                    {'name': 'title', 'type': 'varchar(200)', 'nullable': 'YES',
                     'kv': None, 'comment': 'header'}]])

    got = _with(db, mod.mysql_schema_columns, 'orders')

    assert got == [{'column': 'id', 'type': 'int', 'nullable': False, 'key': 'PRI',
                    'comment': ''},
                   {'column': 'title', 'type': 'varchar(200)', 'nullable': True,
                    'key': '', 'comment': 'header'}]
    assert db.calls[1][1] == ('orders',)


def test_columns_missing_table_raises_before_reading():
    """"It is not here" must precede the query, not follow an error."""
    db = _Db(one=[None])

    with pytest.raises(KeyError, match='table .ghost. is not in the current database'):
        _with(db, mod.mysql_schema_columns, 'ghost')

    assert len(db.calls) == 1                    # the second query did not go out


# ————— find —————


def test_find_searches_columns_and_tables_by_substring():
    db = _Db(many=[[{'table_name': 'film_tag', 'column_name': 'film_id'}]])

    got = _with(db, mod.mysql_schema_find, 'film')

    assert got == [{'table': 'film_tag', 'column': 'film_id'}]
    assert db.calls[0][1] == ('%film%', '%film%')


def test_find_nothing_returns_empty():
    db = _Db(many=[[]])

    assert _with(db, mod.mysql_schema_find, 'nothing') == []


# ————— stand-ins —————


def _with(db, fn, *args):
    """The coroutine of a module function under the substituted manager — like in battle, but without a database.

    The patch must live until the coroutine ends: `asyncio.run` will execute a returned but
    not yet started one already under the real manager.
    """

    async def call():
        saved, mod.mysql_get_db_async = mod.mysql_get_db_async, lambda *a, **kw: db
        try:
            return await fn(*args)
        finally:
            mod.mysql_get_db_async = saved

    return asyncio.run(call())


class _Db:
    """A context manager and a cursor in one: a queue of answers for each call."""

    def __init__(self, one=None, many=None):
        self.calls = []
        self._one = list(one or [])
        self._many = list(many or [])

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, sql, params=None):
        self.calls.append((sql, params))

    async def fetchone(self):
        return self._one.pop(0) if self._one else None

    async def fetchall(self):
        return self._many.pop(0) if self._many else None
