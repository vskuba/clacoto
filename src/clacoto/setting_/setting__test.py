"""`setting__test`: reading, upsert and deletion of settings — offline, the database is a double.

`mysql_get_db_async` is replaced with a fake cursor with a query log: we check how
the scope condition is assembled (`None` = `IS NULL`, not "any"), the order of the
upsert steps (UPDATE → presence check → INSERT) and the paths to `default`. The
tests do not go to a live MySQL and do not require `.env` to work.
"""
import asyncio
import sys
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import setting_` trips over
# the neighbouring `setting_.py`; we arrange the paths the same way the layer's own
# modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

import clacoto.setting_.setting_ as mod


# ————— database double —————


class _DB:
    """Fake cursor: queries go into `queries`, `fetchone` answers come from a queue."""

    def __init__(self, replies=(), rowcounts=()):
        self.queries = []          # [(sql, params), ...] in order
        self.commits = 0
        self._replies = list(replies)
        self._rowcounts = list(rowcounts)
        self.rowcount = 0
        self.connection = _Conn(self)

    async def execute(self, sql, params=None):
        self.queries.append((sql, params))
        if self._rowcounts:
            self.rowcount = self._rowcounts.pop(0)

    async def fetchone(self):
        return self._replies.pop(0) if self._replies else None


class _Conn:
    def __init__(self, db):
        self._db = db

    async def commit(self):
        self._db.commits += 1


class _Ctx:
    def __init__(self, db):
        self._db = db

    async def __aenter__(self):
        return self._db

    async def __aexit__(self, *exc):
        return False


def _wire(monkeypatch, replies=(), rowcounts=()):
    db = _DB(replies=replies, rowcounts=rowcounts)
    monkeypatch.setattr(mod, 'mysql_get_db_async', lambda *a, **k: _Ctx(db))
    return db


# ————— scope condition —————


def test_scope_condition_general_is_null_pair():
    """No scope — both columns `IS NULL`: a general row and a user one are different."""
    condition, params = mod._scope_condition(None, None)
    assert condition == 'user_id IS NULL AND node_id IS NULL'
    assert params == []


def test_scope_condition_user_scope_binds_only_user():
    """User scope: `user_id = %s`, the node still `IS NULL`."""
    condition, params = mod._scope_condition(5, None)
    assert condition == 'user_id = %s AND node_id IS NULL'
    assert params == [5]


def test_scope_condition_node_scope_params_follow_sql():
    """Node scope: the parameter order must follow the order of `%s` in the SQL."""
    condition, params = mod._scope_condition(None, 7)
    assert condition == 'user_id IS NULL AND node_id = %s'
    assert params == [7]


def test_scope_condition_both_params_in_sql_order():
    """Both scopes — two placeholders and two parameters in the same order."""
    condition, params = mod._scope_condition(5, 7)
    assert condition == 'user_id = %s AND node_id = %s'
    assert params == [5, 7]


def test_scope_condition_zero_is_not_null():
    """`0` is an id, not "empty": zero is bound as a parameter, not `IS NULL`."""
    condition, params = mod._scope_condition(0, 0)
    assert condition == 'user_id = %s AND node_id = %s'
    assert params == [0, 0]


# ————— setting_get —————


def test_get_returns_stored_value_with_general_scope(monkeypatch):
    """The row exists — the answer "as stored"; the query is built for the general scope."""
    db = _wire(monkeypatch, replies=[{'value': '42'}])

    async def use():
        return await mod.setting_get('feature.enabled')

    assert asyncio.run(use()) == '42'
    sql, params = db.queries[0]
    assert sql.startswith('SELECT value FROM setting WHERE `key` = %s AND')
    assert 'user_id IS NULL AND node_id IS NULL' in sql
    assert params == ['feature.enabled']


def test_get_default_when_row_missing(monkeypatch):
    """No row — `default`, not an empty string and not None against the contract."""
    db = _wire(monkeypatch, replies=[None])

    async def use():
        return await mod.setting_get('missing.key', default='fallback')

    assert asyncio.run(use()) == 'fallback'
    assert len(db.queries) == 1  # one SELECT, no extra digging


def test_get_default_is_none_by_default(monkeypatch):
    """`default` not named — a missing setting answers None."""
    _wire(monkeypatch, replies=[None])

    async def use():
        return await mod.setting_get('missing.key')

    assert asyncio.run(use()) is None


def test_get_handles_tuple_row(monkeypatch):
    """The cursor returns a tuple, not a dict — take the first field, do not break."""
    _wire(monkeypatch, replies=[('abc',)])

    async def use():
        return await mod.setting_get('k')

    assert asyncio.run(use()) == 'abc'


def test_get_user_scope_binds_user_after_key(monkeypatch):
    """User scope: parameters go `[key, user_id]` following the SQL placeholders."""
    db = _wire(monkeypatch, replies=[{'value': 'v'}])

    async def use():
        return await mod.setting_get('k', user_id=3)

    assert asyncio.run(use()) == 'v'
    sql, params = db.queries[0]
    assert 'user_id = %s AND node_id IS NULL' in sql
    assert params == ['k', 3]


def test_get_user_scope_does_not_match_general_row(monkeypatch):
    """`user_id` named — the condition holds `user_id = %s`: a general row is not found this way."""
    db = _wire(monkeypatch, replies=[None])

    async def use():
        return await mod.setting_get('k', user_id=3, node_id=9)

    asyncio.run(use())
    sql, params = db.queries[0]
    assert 'user_id = %s' in sql and 'node_id = %s' in sql
    assert params == ['k', 3, 9]


# ————— setting_set —————


def test_set_updates_existing_row_and_commits(monkeypatch):
    """UPDATE touched the row — the write ends there: one query and one commit."""
    db = _wire(monkeypatch, rowcounts=[1])

    async def use():
        return await mod.setting_set('k', 'v', dynamic=1)

    assert asyncio.run(use()) is True
    assert len(db.queries) == 1
    sql, params = db.queries[0]
    assert sql.startswith('UPDATE setting SET value = %s, dynamic = %s')
    assert params == ['v', 1, 'k']
    assert db.commits == 1


def test_set_stringifies_non_string_value(monkeypatch):
    """The value is converted to a string: the number 7 goes to the database as `'7'`."""
    db = _wire(monkeypatch, rowcounts=[1])

    async def use():
        return await mod.setting_set('k', 7)

    asyncio.run(use())
    _, params = db.queries[0]
    assert params == ['7', 0, 'k']  # dynamic defaults to 0


def test_set_inserts_when_row_absent(monkeypatch):
    """UPDATE touched nothing and there is no row — three steps: UPDATE, check, INSERT."""
    db = _wire(monkeypatch, replies=[None], rowcounts=[0])

    async def use():
        return await mod.setting_set('k', 'v', user_id=3, node_id=9, dynamic=1)

    assert asyncio.run(use()) is True
    assert len(db.queries) == 3
    assert db.queries[1][0].startswith('SELECT id FROM setting')
    sql, params = db.queries[2]
    assert sql.startswith('INSERT INTO setting (`key`, value, user_id, node_id, dynamic)')
    assert params == ('k', 'v', 3, 9, 1)
    assert db.commits == 1


def test_set_no_second_insert_when_row_exists_but_value_unchanged(monkeypatch):
    """rowcount 0 also when the value did not change: the check found the row — INSERT spared."""
    db = _wire(monkeypatch, replies=[{'id': 5}], rowcounts=[0])

    async def use():
        return await mod.setting_set('k', 'same')

    asyncio.run(use())
    assert len(db.queries) == 2  # UPDATE + SELECT, no row doubling
    assert not any(q[0].startswith('INSERT') for q in db.queries)


def test_set_select_checks_same_scope(monkeypatch):
    """The presence check looks in the same scope as the UPDATE — not across all rows."""
    db = _wire(monkeypatch, replies=[{'id': 5}], rowcounts=[0])

    async def use():
        return await mod.setting_set('k', 'v', user_id=3)

    asyncio.run(use())
    sql, params = db.queries[1]
    assert 'user_id = %s AND node_id IS NULL' in sql
    assert params == ['k', 3]


# ————— setting_delete —————


def test_delete_builds_scoped_delete_and_commits(monkeypatch):
    """DELETE in the general scope: `IS NULL` in both columns, a commit, answer True."""
    db = _wire(monkeypatch, rowcounts=[1])

    async def use():
        return await mod.setting_delete('k')

    assert asyncio.run(use()) is True
    sql, params = db.queries[0]
    assert sql == ('DELETE FROM setting WHERE `key` = %s '
                   'AND user_id IS NULL AND node_id IS NULL')
    assert params == ['k']
    assert db.commits == 1


def test_delete_true_without_rows_scope_untouched_by_rowcount(monkeypatch):
    """Nothing to delete — still True: success is not measured by the row count."""
    db = _wire(monkeypatch, rowcounts=[0])

    async def use():
        return await mod.setting_delete('k', node_id=4)

    assert asyncio.run(use()) is True
    _, params = db.queries[0]
    assert params == ['k', 4]
