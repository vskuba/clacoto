"""`mysql_table_test`: column metadata from comments — the connection is substituted.

Offline strategy: `mysql_get_db_async` is the only door; we substitute it
with a fake manager. Parsing the comment `key: value|…` and the rule "any
failure — an empty dictionary" are the whole logic of the module; that is what we check.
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

import clacoto.mysql_.mysql_table as mod


def test_metadata_parses_keyed_comment():
    db = _Db(rows=[{'Field': 'title', 'Comment': 'label: Заголовок|type:str'},
                   {'Field': 'url', 'Comment': 'hint: http://хост:80/путь'}])

    got = _with(db, mod.mysql_table_metadata_get, 'users')

    assert got['title'] == {'comment': 'label: Заголовок|type:str',
                            'comment_metadata': {'label': 'Заголовок', 'type': 'str'}}
    # a second colon in the value is not a separator: we cut once, the key is split off first
    assert got['url']['comment_metadata'] == {'hint': 'http://хост:80/путь'}
    assert db.calls == ['SHOW FULL COLUMNS FROM `users`']


def test_metadata_empty_and_prose_comments_are_empty_dicts():
    db = _Db(rows=[{'Field': 'a', 'Comment': None},
                   {'Field': 'b', 'Comment': 'Просто описание по-русски'}])

    got = _with(db, mod.mysql_table_metadata_get, 't')

    assert got['a'] == {'comment': '', 'comment_metadata': {}}
    assert got['b'] == {'comment': 'Просто описание по-русски',
                        'comment_metadata': {}}          # prose — not metadata


def test_metadata_failure_is_empty_not_exception():
    """Metadata is an ornament: a broken table must not bring down what asks for it."""
    db = _Db(boom=RuntimeError('таблицы нет'))

    assert _with(db, mod.mysql_table_metadata_get, 'призрак') == {}


# ————— stand-ins —————


def _with(db, fn, *args):
    """The patch must live to the end of the coroutine: hence `await` inside, not around."""

    async def call():
        saved, mod.mysql_get_db_async = mod.mysql_get_db_async, lambda *a, **kw: db
        try:
            return await fn(*args)
        finally:
            mod.mysql_get_db_async = saved

    return asyncio.run(call())


class _Db:
    def __init__(self, rows=None, boom=None):
        self.calls = []
        self._rows = rows or []
        self.boom = boom

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, sql):
        self.calls.append(sql)
        if self.boom:
            raise self.boom

    async def fetchall(self):
        return self._rows
