"""MySQL connections of a project: the url, one connection, a shared async pool.

Search: mysql connection from project settings, async mysql pool, close mysql pool, mysql url.
Documentation: mysql_query

The query tools and the repository classes take their connections here; the drivers load at call
time, so importing the module costs nothing.
"""
from __future__ import annotations

import asyncio
import time

from typing import Optional

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# aiomysql (~12 MB RSS) is imported on first pool use, not here: this module is imported
# by the whole browser/mysql family, and every pytest worker collects every test file —
# a top-level import would land in all workers at once. The type names below live in
# annotations only (strings, via __future__); `_create_pool` at the bottom forwards to it.
# pymysql (~21 MB RSS) follows the same rule: imported on first connection, not here.
# `import pymysql` brings cursors and converters with it (the package imports them itself).
__getattr__, _lazy = function_lazy_importer(globals(), {
    'pymysql': ('pymysql', None),
})

from clacoto_tools.config_.config_ import config_get
from clacoto_tools.logging_.logging_ import logger_info
from clacoto_tools.mysql_.mysql_log import mysql_log_line
from clacoto_tools.mysql_.mysql_watch import mysql_watch_note

pool: Optional[aiomysql.Pool] = None
pool_lock = asyncio.Lock()

# Counter of issued connections — only for diagnosing pool hangs (see __aenter__/__aexit__).
# It lets logs pair acquire/release of the same checkout and find a dangling "tail".
_conn_seq = 0

# ⚠⚠ **Printing every query and every pool checkout is debug tracing, and in
# production it costs gigabytes.** Measured on a live server: a worker wrote 6832 lines
# per minute, 6809 of them from these two prints. A gigabyte and a half of logs per day from one
# container, with twenty-three useful lines per minute.
#
# ⚠ **The default is as before: "print".** The switch is set in the shared library,
# and a silent behaviour change would catch neighbouring projects off guard: a person looks
# for a query in the journal, and it is no longer there, and the reason is in someone else's commit.
#
# They are switched off **separately**, because they debug different things: `QUERIES` — what exactly
# was asked of the database, `POOL` — where the connections went. The latter is needed rarely and only
# on suspicion of a leak.
LOG_QUERIES = str(config_get('MYSQL_LOG_QUERIES', '1')).strip().lower() \
    not in ('0', 'false', 'no', 'off')
LOG_POOL = str(config_get('MYSQL_LOG_POOL', '1')).strip().lower() \
    not in ('0', 'false', 'no', 'off')

host = config_get('MYSQL_HOST', 'mysql')
port = int(config_get('MYSQL_PORT', '3306'))
user = config_get('MYSQL_USER', 'developer')
password = config_get('MYSQL_PASSWORD', 'password')
db = config_get('MYSQL_DATABASE', 'project')


class MySQLConnectionManager:
    """Own implementation of an asynchronous context manager for the database"""

    def __init__(self, host: str = '', port: int = 0):
        self.pool = None
        self.conn = None
        self.cursor_ctx = None
        # this process's address: empty — takes it from `.env` (see `mysql_pool_get`)
        self._host = host
        self._port = port
        # We initialize with an empty string or None, but handle it in __getattr__
        self._cursor = None
        self._seq = None

    async def __aenter__(self):
        self.pool = await mysql_pool_get(self._host, self._port)
        self.conn = await self.pool.acquire()

        global _conn_seq
        _conn_seq += 1
        self._seq = _conn_seq
        if LOG_POOL:
            logger_info(f"[MySQL POOL] acquire #{self._seq}: used={len(self.pool._used)} free={self.pool.freesize} size={self.pool.size}")

        # If anything after acquire() fails (including asyncio.CancelledError when the client
        # aborts the query) — __aenter__ will not return self, and Python will NOT call __aexit__
        # (that is how async with works: cleanup only on a successful enter). Without this try
        # the connection stays in pool._used forever — the visible effect: MySQL shows ordinary
        # "Sleep" connections while the application's pool counts them occupied forever,
        # until maxsize is exhausted and every database query starts hanging on acquire().
        try:
            self.cursor_ctx = self.conn.cursor()
            self._cursor = await self.cursor_ctx.__aenter__()
        except BaseException:
            # ⚠ This print **always stays**: it is not about the query stream, it is about
            # a broken checkout — that is, about the trouble that makes the pool leak.
            logger_info(f"[MySQL POOL] acquire #{self._seq} failed before enter, releasing")
            await self.pool.release(self.conn)
            self.conn = None
            raise
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        try:
            if self.cursor_ctx:
                await self.cursor_ctx.__aexit__(exc_type, exc_val, exc_tb)
        finally:
            if self.conn and self.pool:
                await self.pool.release(self.conn)
                if LOG_POOL:
                    logger_info(f"[MySQL POOL] release #{self._seq}: used={len(self.pool._used)} free={self.pool.freesize} size={self.pool.size}")

    def __getattr__(self, name):
        # If the cursor is not created yet (a call before async with), raise a clear exception
        if self._cursor is None:
            raise AttributeError(
                f"'{self.__class__.__name__}' object has no attribute '{name}'. "
                f"Make sure you call this method STRICTLY inside the 'async with db:'"
            )
        return getattr(self._cursor, name)

    async def execute(self, query, args=None):
        # The execute method must be explicitly defined in the class (not through __getattr__)
        # We check the initialization before running
        if self._cursor is None:
            raise RuntimeError("Attempt to run execute() outside the 'async with db:' context")

        if LOG_QUERIES:
            logger_info(mysql_log_line(query, args))

        # ⚠ The timing runs **always**, regardless of `LOG_QUERIES`: printing every
        # query and counting queries are different things, and they are switched off separately. Printing costs
        # gigabytes of logs, the counter — a dict in memory; it is switched off by its own
        # switch (`mysql_watch_on/off`), and it is off by default.
        started = time.perf_counter()
        try:
            result = await self._cursor.execute(query, args)
        except Exception as e:
            logger_info(f"[MySQL ERROR]: {str(e)} | Query: {query}")
            raise

        mysql_watch_note(query, args, (time.perf_counter() - started) * 1000,
                         self._cursor.rowcount)
        return result

    async def executemany(self, query, args):
        if self._cursor is None:
            raise RuntimeError("Attempt to run executemany() outside the 'async with db:' context")

        if LOG_QUERIES:
            logger_info(f"[MySQL SQL Many]: {query} | Count: {len(args)}")

        started = time.perf_counter()
        try:
            result = await self._cursor.executemany(query, args)
        except Exception as e:
            logger_info(f"[MySQL ERROR Many]: {str(e)}")
            raise

        # We do not put batch-insert values into the counter: there are as many of them as
        # rows, and the first one is no different from the last.
        mysql_watch_note(query, None, (time.perf_counter() - started) * 1000,
                         self._cursor.rowcount)
        return result


class LoggingCursor:
    def __init__(self, cursor_ctx):
        self._ctx = cursor_ctx
        self._cursor = None

    async def __aenter__(self):
        # We enter the original aiomysql context manager
        self._cursor = await self._ctx.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        # We exit it
        return await self._ctx.__aexit__(exc_type, exc_val, exc_tb)

    def __getattr__(self, name):
        return getattr(self._cursor, name)

    async def execute(self, query, args=None):
        if LOG_QUERIES:
            logger_info(mysql_log_line(query, args))

        started = time.perf_counter()
        try:
            result = await self._cursor.execute(query, args)
        except Exception as e:
            # We log the error if the query failed
            logger_info(f"[MySQL ERROR]: {str(e)} | Query: {query}")
            raise  # We pass the exception further so it is handled in the application

        mysql_watch_note(query, args, (time.perf_counter() - started) * 1000,
                         self._cursor.rowcount)
        return result

    async def executemany(self, query, args):
        if LOG_QUERIES:
            logger_info(f"[MySQL SQL Many]: {query} | Count: {len(args)}")

        started = time.perf_counter()
        try:
            result = await self._cursor.executemany(query, args)
        except Exception as e:
            logger_info(f"[MySQL ERROR Many]: {str(e)}")
            raise

        mysql_watch_note(query, None, (time.perf_counter() - started) * 1000,
                         self._cursor.rowcount)
        return result


def mysql_get_url() -> str:
    """The database address as a `mysql://…` string — built from environment settings.

    Search: database address as a mysql url, connection string from env settings, build the db url

    ⚠ It contains the password in plain text: do not put it into the journal,
    into command output or into an error text.
    """
    return f'mysql://{user}:{password}@{host}:{port}/{db}'


def mysql_conn_get() -> pymysql.Connection:
    """A separate synchronous connection to the database — past the pool, rows as dicts.

    Search: single sync connection past the pool, direct mysql connection rows as dicts, one connection without the pool

    Returns:
        pymysql.Connection: a new connection, `utf8mb4`, `DictCursor`.

    ⚠ The connection is **not from the pool**, and the caller closes it. Asynchronous
    application code needs not this entry but `mysql_get_db_async`.
    """
    _lazy('pymysql')
    return pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=db,
        cursorclass=pymysql.cursors.DictCursor,
        charset='utf8mb4'  # Recommended for correct work with text/emoji
    )


def mysql_get_db():
    """A synchronous connection as a generator — for FastAPI dependencies (`Depends`).

    Search: sync db connection as a generator, connection for fastapi depends, yield the database session

    Yields:
        pymysql.Connection: the connection; it closes in `finally` once the dependency
        has run.

    ⚠ It does not run the transaction for the caller: `commit` stays with them.
    """
    connection = mysql_conn_get()
    try:
        yield connection
    finally:
        connection.close()


def mysql_get_db_async(host: str = '', port: int = 0):
    """A cursor from the shared pool — the usual way to reach the database: `async with … as db`.

    Search: cursor from the shared async pool, async with db query the database, the usual async way to the db

    Args:
        host: the database address for this process; empty — as in `.env`. From the host this is
            `mysql_host_address()`: the container name is not visible from here.
        port: the outward port; empty — `MYSQL_PORT` from `.env`.

    Returns:
        MySQLConnectionManager: the context manager; inside — a cursor with rows as
        dicts, the connection returns to the pool on exit.

    ⚠ The function itself is **not a coroutine**: no `await` before it is needed, the work starts
    inside `async with`.

    ⚠ The pool is created with `autocommit=True` — no separate transaction opens,
    each query commits on its own.

    ⚠ The `host`/`port` parameters act only on the very first pool creation
    in the process: an override that arrives to an already live pool changes nothing.
    """
    return MySQLConnectionManager(host, port)


async def mysql_pool_get(host: str = '', port: int = 0) -> Pool:
    """The shared pool of database connections — one per process, created on first use.

    Search: shared pool of database connections, one mysql pool per process, get or create the connection pool

    Args:
        host: the database address instead of the `.env` one; empty — `.env` as is.
        port: the port instead of `MYSQL_PORT`; empty — `.env` as is.

    Returns:
        An aiomysql pool: 5–10 connections, autocommit, DictCursor.

    ⚠ The pool sits in a module variable and is bound to the event loop it was created in.
    An address override is seen only by the call that created the pool.
    An import by the long form (`clacoto_tools.mysql_.mysql_`) loads the module a second time —
    and there become two pools.
    """
    global pool
    if pool is None:
        import aiomysql
        async with pool_lock:
            loop = asyncio.get_running_loop()
            pool = await _create_pool(
                host=host or globals()['host'],
                port=port or globals()['port'],
                user=user,
                password=password,
                db=db,
                autocommit=True,
                cursorclass=aiomysql.DictCursor,
                charset='utf8mb4',
                minsize=5,
                maxsize=10,
                loop=loop
            )

    return pool


async def mysql_pool_close():
    """Close the shared pool and wait until the connections are released — at application shutdown.

    Search: close the shared pool at shutdown, wait for db connections to release, clean pool shutdown

    ⚠ It resets the module variable, so the next `mysql_pool_get` creates a new pool
    again. In a cronjob this is a mandatory `finally`: without closing, the process will not exit
    until the connections drop out on a timeout.
    """
    global pool
    if pool is not None:
        pool.close()
        await pool.wait_closed()
        pool = None


async def _create_pool(**kwargs):
    """The aiomysql pool factory, imported on first use (the library costs ~12 MB RSS).

    A module-level name on purpose: the tests substitute it with a fake via
    `monkeypatch.setattr(mod, '_create_pool', ...)`, and the production call in
    `mysql_pool_get` goes through this same global.
    """
    from aiomysql.pool import _create_pool as _aiomysql_create_pool
    return await _aiomysql_create_pool(**kwargs)
