"""`mysql__test`: the connection manager and the pool — aiomysql is substituted, the logic is own.

Offline strategy: the database and the pool are `mysql_pool_get`/`_create_pool`/`pymysql`,
we substitute all of it with doubles that count. We check what in a live pool is visible
only through hangs: a connection returns on any exit, and on a break
between `acquire` and entering the cursor — especially (otherwise the pool "leaks").
"""
import asyncio
import importlib
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.mysql_.mysql_ as mod


# ————— entry outside the context —————


def test_execute_outside_context_is_runtime_error():
    db = mod.MySQLConnectionManager()

    with pytest.raises(RuntimeError, match="outside the 'async with db:'"):
        asyncio.run(db.execute('SELECT 1'))


def test_any_attribute_outside_context_explains_how_to_enter():
    db = mod.MySQLConnectionManager()

    with pytest.raises(AttributeError, match="async with db"):
        db.fetchone


# ————— context manager: the connection is always returned —————


def test_context_returns_connection(monkeypatch):
    pool, logs, notes = _wire(monkeypatch)

    async def use():
        async with mod.mysql_get_db_async('h', 1) as db:
            assert await db.execute('SELECT x', (1,)) == 'ok'

    asyncio.run(use())

    assert len(pool.released) == 1
    assert notes and notes[0][0] == 'SELECT x' and notes[0][3] == 3  # the rowcount reached the counter
    assert any('SQL' in line for line in logs)  # query printing per LOG_QUERIES


def test_connection_released_when_cursor_enter_fails(monkeypatch):
    # ⚠ A break between acquire() and entering the cursor: Python does not call __aexit__,
    # and without the matching branch in __aenter__ the connection drowns in the pool forever.
    pool, logs, _ = _wire(monkeypatch, fail_enter=True)

    async def use():
        async with mod.mysql_get_db_async():
            pass

    with pytest.raises(RuntimeError, match='cursor did not open'):
        asyncio.run(use())

    assert len(pool.released) == 1
    assert any('releasing' in line for line in logs)


def test_error_is_logged_and_raised(monkeypatch):
    pool, logs, notes = _wire(monkeypatch, cursor_fails=True)

    async def use():
        async with mod.mysql_get_db_async() as db:
            await db.execute('DELETE FROM t')

    with pytest.raises(RuntimeError, match='deadlock'):
        asyncio.run(use())

    assert any('[MySQL ERROR]' in line and 'deadlock' in line and 'DELETE FROM t' in line
               for line in logs)
    assert notes == []  # a broken query does not enter the counter
    assert len(pool.released) == 1  # and on error the connection is returned


def test_executemany_logs_count_not_values(monkeypatch):
    pool, logs, notes = _wire(monkeypatch)

    async def use():
        async with mod.mysql_get_db_async() as db:
            await db.executemany('INSERT INTO t VALUES (%s)', [(1,), (2,)])

    asyncio.run(use())

    assert any('SQL Many' in line and 'Count: 2' in line for line in logs)
    assert notes[0][1] is None  # batch values do not enter the counter


# ————— the cursor wrapper —————


def test_logging_cursor_logs_and_counts(monkeypatch):
    logs, notes = [], []
    _sensors(monkeypatch, logs, notes)
    monkeypatch.setattr(mod, 'LOG_QUERIES', True)
    ctx = _CursorCM()

    async def use():
        async with mod.LoggingCursor(ctx) as cur:
            await cur.execute('SELECT 1')

    asyncio.run(use())

    assert any('SELECT 1' in line for line in logs)
    assert notes[0][0] == 'SELECT 1'


# ————— the address and synchronous entries —————


def test_get_url_from_module_settings(monkeypatch):
    monkeypatch.setattr(mod, 'host', 'db.local')
    monkeypatch.setattr(mod, 'port', 3307)
    monkeypatch.setattr(mod, 'user', 'dev')
    monkeypatch.setattr(mod, 'password', 'pw')
    monkeypatch.setattr(mod, 'db', 'project')

    assert mod.mysql_get_url() == 'mysql://dev:pw@db.local:3307/project'


def test_conn_get_opens_dict_cursor_utf8(monkeypatch):
    seen = {}

    def connect(**kw):
        seen.update(kw)
        return 'connection'

    _pymysql(monkeypatch, connect)
    got = mod.mysql_conn_get()

    assert got == 'connection'
    assert seen['database'] == mod.db and seen['charset'] == 'utf8mb4'


def test_get_db_closes_when_dependency_ends(monkeypatch):
    closed = []
    monkeypatch.setattr(mod, 'mysql_conn_get', lambda: _SyncConn(closed))

    for conn in mod.mysql_get_db():
        got = conn

    assert got.closed == ['closed']  # the FastAPI dependency has run — the connection is closed


# ————— the pool —————


def test_pool_created_once_with_sane_limits(monkeypatch):
    _reset_pool(monkeypatch)
    created = []

    async def create(**kw):
        created.append(kw)
        return _Pool()

    monkeypatch.setattr(mod, '_create_pool', create)

    async def use():
        first = await mod.mysql_pool_get()
        second = await mod.mysql_pool_get()
        assert first is second

    asyncio.run(use())

    assert len(created) == 1
    assert created[0]['minsize'] == 5 and created[0]['maxsize'] == 10
    assert created[0]['autocommit'] is True  # every query is its own transaction


def test_pool_close_forgets_it(monkeypatch):
    _reset_pool(monkeypatch)
    pool = _Pool()
    mod.pool = pool
    closed = []
    pool.close = lambda: closed.append('close')

    async def wait_closed():
        closed.append('waited')

    pool.wait_closed = wait_closed

    asyncio.run(mod.mysql_pool_close())

    assert closed == ['close', 'waited']
    assert mod.pool is None  # the next pool_get will create a new one


# ————— the tracing switches —————


@pytest.mark.parametrize('value,expected', [('1', True), ('off', False),
                                            ('FALSE', False), ('', True)])
def test_log_switches_from_env(monkeypatch, value, expected):
    # They are set once at import — we check via a module reload.
    try:
        monkeypatch.setenv('MYSQL_LOG_QUERIES', value)
        importlib.reload(mod)
        assert mod.LOG_QUERIES is expected
    finally:
        monkeypatch.undo()
        importlib.reload(mod)


def test_log_switches_default_to_printing():
    # The default is "print" — a silent behaviour change would catch the neighbours off guard.
    assert mod.LOG_QUERIES is True and mod.LOG_POOL is True


# ————— helpers —————


def _wire(monkeypatch, fail_enter=False, cursor_fails=False):
    """Installs the pool double and the log/counter sinks; returns (pool, logs, notes)."""
    pool = _Pool(fail_enter=fail_enter, cursor_fails=cursor_fails)

    async def fake_get(host='', port=0):
        return pool

    logs, notes = [], []
    monkeypatch.setattr(mod, 'mysql_pool_get', fake_get)
    _sensors(monkeypatch, logs, notes)
    monkeypatch.setattr(mod, 'LOG_QUERIES', True)
    monkeypatch.setattr(mod, 'LOG_POOL', True)

    return pool, logs, notes


def _sensors(monkeypatch, logs, notes):
    monkeypatch.setattr(mod, 'logger_info', lambda text='?', *a: logs.append(str(text)))
    monkeypatch.setattr(mod, 'mysql_watch_note',
                        lambda query, args, ms, rowcount=0: notes.append((query, args, ms, rowcount)))


def _pymysql(monkeypatch, connect):
    import pymysql

    monkeypatch.setattr(mod, 'pymysql', pymysql)
    monkeypatch.setattr(mod.pymysql, 'connect', connect)


def _reset_pool(monkeypatch):
    monkeypatch.setattr(mod, 'pool', None)
    monkeypatch.setattr(mod, 'pool_lock', asyncio.Lock())  # the lock is bound to its own loop


class _Pool:
    def __init__(self, fail_enter=False, cursor_fails=False):
        self._used, self.released = [], []
        self.freesize, self.size = 2, 3
        self._fail = fail_enter
        self._cursor_fails = cursor_fails

    async def acquire(self):
        conn = _Conn(_CursorCM(fail=self._fail, fails=self._cursor_fails))
        self._used.append(conn)

        return conn

    async def release(self, conn):
        self.released.append(conn)
        if conn in self._used:
            self._used.remove(conn)


class _Conn:
    def __init__(self, cm):
        self._cm = cm

    def cursor(self):
        return self._cm


class _CursorCM:
    def __init__(self, fail=False, fails=False):
        self._fail, self._fails = fail, fails
        self.exited = []

    async def __aenter__(self):
        if self._fail:
            raise RuntimeError('cursor did not open')
        return _Cur(self._fails)

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        self.exited.append(exc_type)
        return False


class _Cur:
    rowcount = 3

    def __init__(self, fails=False):
        self._fails = fails

    async def execute(self, query, args=None):
        if self._fails:
            raise RuntimeError('deadlock')
        return 'ok'

    async def executemany(self, query, args):
        return 'ok'


class _SyncConn:
    def __init__(self, closed):
        self.closed = closed

    def close(self):
        self.closed.append('closed')
