"""`abstract_repository_test`: the base repository — SQL assembly and decisions offline.

Strategy: the database is stood in for by doubles (`mysql_get_db_async`/`mysql_get_db`),
and we check our own part — how `WHERE`/`SET`/`ORDER BY` are cut, in what order the
values travel, what the empty and error branches return (`ValueError`, `False`, `0`).
There is no live MySQL: neither connections nor network.
"""
import asyncio
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path; we unfold the paths the same
# way the layer modules do — the repository root first.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.mysql_.repository.abstract_repository as mod
from clacoto.mysql_.repository.abstract_repository import AbstractRepository


class _UsersRepo(AbstractRepository):
    def table_name_get(self) -> str:
        return 'users'


# ————— the table name —————


def test_table_name_comes_from_subclass(monkeypatch):
    """The constructor calls the heir's `table_name_get` — further on all SQL goes with that name."""
    repo = _UsersRepo()
    assert repo.table_name == 'users'

    db = _AsyncDB()
    _wire_async(monkeypatch, db)
    asyncio.run(repo.find(1))
    assert db.calls[0][0] == 'SELECT * FROM `users` WHERE id = %s'


# ————— find / find_one_by —————


def test_find_passes_id_and_returns_row(monkeypatch):
    db = _AsyncDB(one={'id': 42, 'name': 'ann'})
    _wire_async(monkeypatch, db)

    got = asyncio.run(_UsersRepo().find(42))

    assert got == {'id': 42, 'name': 'ann'}
    assert db.calls == [('SELECT * FROM `users` WHERE id = %s', 42)]


def test_find_one_by_joins_criteria_in_dict_order(monkeypatch):
    db = _AsyncDB(one={'id': 3})
    _wire_async(monkeypatch, db)

    got = asyncio.run(_UsersRepo().find_one_by({'email': 'a@b.c', 'active': 1}))

    assert got == {'id': 3}
    sql, values = db.calls[0]
    assert sql == 'SELECT * FROM `users` WHERE `email` = %s AND `active` = %s LIMIT 1'
    assert values == ('a@b.c', 1)  # the value order is the dict key order


def test_find_one_by_order_by_goes_before_limit(monkeypatch):
    db = _AsyncDB()
    _wire_async(monkeypatch, db)

    asyncio.run(_UsersRepo().find_one_by({'k': 'v'}, order_by='`created_at` DESC'))

    assert db.calls[0][0] == \
        'SELECT * FROM `users` WHERE `k` = %s ORDER BY `created_at` DESC LIMIT 1'

    db2 = _AsyncDB()
    _wire_async(monkeypatch, db2)
    asyncio.run(_UsersRepo().find_one_by({'k': 'v'}))
    assert 'ORDER BY' not in db2.calls[0][0]


def test_find_one_by_non_async_builds_same_sql_via_cursor(monkeypatch):
    conn = _SyncConn(one={'id': 9})
    _wire_sync(monkeypatch, conn)

    got = _UsersRepo().find_one_by_non_async({'state': 'new', 'n': 2}, order_by='id ASC')

    assert got == {'id': 9}
    sql, values = conn.cursor_calls[0]
    assert sql == 'SELECT * FROM `users` WHERE `state` = %s AND `n` = %s ORDER BY id ASC LIMIT 1'
    assert values == ('new', 2)


# ————— find_by —————


def test_find_by_without_criteria_has_no_where(monkeypatch):
    db = _AsyncDB(many=[{'id': 1}, {'id': 2}])
    _wire_async(monkeypatch, db)

    got = asyncio.run(_UsersRepo().find_by({}))

    assert got == [{'id': 1}, {'id': 2}]
    assert db.calls == [('SELECT * FROM `users`', ())]


def test_find_by_with_criteria_and_order_by(monkeypatch):
    db = _AsyncDB(many=[])
    _wire_async(monkeypatch, db)

    got = asyncio.run(_UsersRepo().find_by({'tag': 'x'}, order_by='id'))

    assert got == []
    assert db.calls[0][0] == 'SELECT * FROM `users` WHERE `tag` = %s ORDER BY id'
    assert db.calls[0][1] == ('x',)


def test_find_by_non_async_without_criteria(monkeypatch):
    conn = _SyncConn(many=[{'id': 1}])
    _wire_sync(monkeypatch, conn)

    got = _UsersRepo().find_by_non_async({})

    assert got == [{'id': 1}]
    assert conn.cursor_calls == [('SELECT * FROM `users`', ())]


def test_find_by_non_async_with_criteria(monkeypatch):
    conn = _SyncConn(many=[])
    _wire_sync(monkeypatch, conn)

    _UsersRepo().find_by_non_async({'a': 1, 'b': 2}, order_by='b DESC')

    sql, values = conn.cursor_calls[0]
    assert sql == 'SELECT * FROM `users` WHERE `a` = %s AND `b` = %s ORDER BY b DESC'
    assert values == (1, 2)


# ————— count_by —————


@pytest.mark.parametrize('row,expected', [
    ({'cnt': 7}, 7),      # DictCursor — the standard answer shape
    ((7,), 7),            # a tuple cursor — the same number as the first field
    (None, 0),            # an empty answer — zero, not a crash on an index
    ({}, 0),              # a dict without the key — zero too
])
def test_count_by_extracts_number_from_either_shape(monkeypatch, row, expected):
    db = _AsyncDB(one=row)
    _wire_async(monkeypatch, db)

    assert asyncio.run(_UsersRepo().count_by({'x': 1})) == expected
    assert db.calls[0][0] == 'SELECT COUNT(*) as cnt FROM `users` WHERE `x` = %s'


def test_count_by_without_criteria_counts_whole_table(monkeypatch):
    db = _AsyncDB(one={'cnt': 3})
    _wire_async(monkeypatch, db)

    assert asyncio.run(_UsersRepo().count_by({})) == 3
    assert db.calls == [('SELECT COUNT(*) as cnt FROM `users`', ())]


# ————— add / add_many —————


def test_add_rejects_empty_data_without_touching_db(monkeypatch):
    db = _AsyncDB()
    _wire_async(monkeypatch, db)

    with pytest.raises(ValueError, match='are empty'):
        asyncio.run(_UsersRepo().add({}))

    assert db.calls == []


def test_add_builds_insert_and_returns_lastrowid(monkeypatch):
    db = _AsyncDB(lastrowid=11, rowcount=1)
    _wire_async(monkeypatch, db)

    got = asyncio.run(_UsersRepo().add({'name': 'ann', 'age': 30}))

    assert got == 11
    sql, values = db.calls[0]
    assert sql == 'INSERT INTO `users` (`name`, `age`) VALUES (%s, %s)'
    assert values == ('ann', 30)


def test_add_many_empty_list_returns_zero_without_db(monkeypatch):
    db = _AsyncDB()
    _wire_async(monkeypatch, db)

    assert asyncio.run(_UsersRepo().add_many([])) == 0
    assert db.calls == []


def test_add_many_orders_values_by_first_row_keys(monkeypatch):
    db = _AsyncDB(rowcount=2)
    _wire_async(monkeypatch, db)

    got = asyncio.run(_UsersRepo().add_many([
        {'a': 1, 'b': 2},
        {'b': 20, 'a': 10},  # a shuffled key order does not shift the columns
    ]))

    assert got == 2
    sql, rows = db.calls[0]
    assert sql == 'INSERT INTO `users` (`a`, `b`) VALUES (%s, %s)'
    assert rows == [(1, 2), (10, 20)]  # the second row is laid out by the keys of the first


# ————— delete / delete_by / update / empty —————


def test_delete_reports_whether_row_gone(monkeypatch):
    db = _AsyncDB(rowcount=1)
    _wire_async(monkeypatch, db)
    assert asyncio.run(_UsersRepo().delete(5)) is True
    assert db.calls[0] == ('DELETE FROM `users` WHERE id = %s', 5)

    db0 = _AsyncDB(rowcount=0)
    _wire_async(monkeypatch, db0)
    assert asyncio.run(_UsersRepo().delete(5)) is False


def test_delete_by_requires_criteria_and_returns_rowcount(monkeypatch):
    db = _AsyncDB()
    _wire_async(monkeypatch, db)
    with pytest.raises(ValueError, match='cannot be empty'):
        asyncio.run(_UsersRepo().delete_by({}))
    assert db.calls == []

    db2 = _AsyncDB(rowcount=4)
    _wire_async(monkeypatch, db2)
    assert asyncio.run(_UsersRepo().delete_by({'a': 1, 'b': 'x'})) == 4
    assert db2.calls[0][0] == 'DELETE FROM `users` WHERE `a` = %s AND `b` = %s'
    assert db2.calls[0][1] == (1, 'x')


def test_update_without_data_is_false_without_db(monkeypatch):
    db = _AsyncDB()
    _wire_async(monkeypatch, db)

    assert asyncio.run(_UsersRepo().update(1, {})) is False
    assert db.calls == []


def test_update_appends_id_after_set_values(monkeypatch):
    db = _AsyncDB(rowcount=1)
    _wire_async(monkeypatch, db)

    assert asyncio.run(_UsersRepo().update(7, {'name': 'bob', 'age': 4})) is True
    sql, values = db.calls[0]
    assert sql == 'UPDATE `users` SET `name` = %s, `age` = %s WHERE id = %s'
    assert values == ('bob', 4, 7)  # id goes last, otherwise a value slips into `WHERE`

    db0 = _AsyncDB(rowcount=0)
    _wire_async(monkeypatch, db0)
    assert asyncio.run(_UsersRepo().update(7, {'name': 'bob'})) is False


def test_empty_truncates_by_delete_and_returns_rowcount(monkeypatch):
    db = _AsyncDB(rowcount=10)
    _wire_async(monkeypatch, db)

    assert asyncio.run(_UsersRepo().empty()) == 10
    assert db.calls == [('DELETE FROM `users`', None)]


# ————— database doubles —————


class _AsyncDB:
    """A double of `MySQLConnectionManager`: writes queries into `calls`, hands out stubs."""

    def __init__(self, one=None, many=None, rowcount=0, lastrowid=0):
        self.calls = []
        self._one, self._many = one, many
        self.rowcount, self.lastrowid = rowcount, lastrowid

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, sql, args=None):
        self.calls.append((sql, args))

    async def executemany(self, sql, seq):
        self.calls.append((sql, seq))

    async def fetchone(self):
        return self._one

    async def fetchall(self):
        return self._many


class _SyncCursor:
    def __init__(self, sink, one=None, many=None):
        self.calls = sink
        self._one, self._many = one, many

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, args=None):
        self.calls.append((sql, args))

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._many


class _SyncConn:
    """A double of `pymysql.Connection`: a cursor that records queries, as in `*_non_async`."""

    def __init__(self, one=None, many=None):
        self.cursor_obj = _SyncCursor([], one=one, many=many)

    @property
    def cursor_calls(self):
        return self.cursor_obj.calls

    def cursor(self):
        return self.cursor_obj

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _wire_async(monkeypatch, db):
    monkeypatch.setattr(mod, 'mysql_get_db_async', lambda *a, **kw: db)


def _wire_sync(monkeypatch, conn):
    def fake_gen():
        yield conn

    monkeypatch.setattr(mod, 'mysql_get_db', fake_gen)
