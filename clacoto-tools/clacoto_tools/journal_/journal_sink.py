"""Journal write: synchronous, with its own connection, and never raises.

Search: journal write that never raises, synchronous log row with its own connection, error record survives the closing event loop
Documentation: journal

## ⚠⚠ Why synchronous while everything around is asynchronous

The logger is called from anywhere: from a request handler, from an `rq` thread, from
a cron job whose event loop is about to close. Asynchronous "background" writes in
the last two cases are **silently lost** — the task does not finish before the process
ends, and the error the journal exists for disappears.

A few milliseconds per error that happens rarely anyway is cheaper than a lost record.

## ⚠⚠ Why its own connection instead of a pool

The pool belongs to the application and lives in its event loop; the `rq` thread and
the cron job cannot reach it. So here is one `pymysql` connection per process under a
lock: writes come from different threads, and a connection is not thread-safe.

⚠ The connection is pinged before every write. The database drops idle ones by
`wait_timeout`, and the journal is silent for days: without a ping the first nightly
error would go into a closed socket.

## ⚠⚠ Raises nothing, and complains only at INFO level

Writing an error must not break what caught that error: otherwise an unavailable
database would turn "the email did not send" into "the process fell".

And the complaint goes through `logger_info`, not `logger_exception`, because the
journal handler listens to ERROR: a complaint about an unavailable database would go on
being written to the same unavailable database, and so on around the circle.
"""

from __future__ import annotations

import threading

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pymysql (~21 MB RSS) at call time, not at import: the type names live in annotations
# only (strings, via __future__); the connection itself comes from mysql_conn_get.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'pymysql': ('pymysql', None),
})

from clacoto_tools.logging_.logging_ import logger_info
from clacoto_tools.mysql_.mysql_ import mysql_conn_get

# Lock for the write: writes come from different threads, and the connection is not thread-safe.
_lock = threading.Lock()

# The process connection. Created on the first write, re-established after a drop.
_conn: pymysql.Connection | None = None


def journal_sink_write(sql: str, row: tuple, what: str = 'journal') -> bool:
    """Execute a journal query and commit. Failure — `False`, without an exception.

    Search: execute the journal query and commit, write a journal row without exceptions, journal insert returns false on failure

    Args:
        sql: the project query — its table and its columns. The layer knows nothing
            about them and should not: what is universal here is the write discipline,
            not the schema.
        row: substitution values.
        what: whose journal — in a word, for the complaint line.

    Returns:
        `True` — written; `False` — did not work out, and this is said in `app.log`.

    ⚠ After a failure the connection is forgotten: the next write creates a new one.
    Otherwise one broken socket would bury the journal until the end of the process.
    """
    with _lock:
        try:
            conn = _connection()
            with conn.cursor() as cursor:
                cursor.execute(sql, row)
            conn.commit()

            return True
        except Exception as e:
            _drop()
            logger_info(f'[{what}] error did not reach the journal: {e}')

            return False


def journal_sink_close() -> None:
    """Close the journal connection. Needed by one-off scripts and tests.

    Search: close the journal connection, drop the journal database connection in a test, finish one-off journal writing

    ⚠ The app does not need to call it: the connection lives as long as the process,
    and closing it on shutdown is pointless — the process ends anyway.
    """
    with _lock:
        _drop()


def _connection() -> pymysql.Connection:
    """A live connection: created on first use, re-established after a drop.

    ⚠ Called only under the lock.
    """
    global _conn

    if _conn is None:
        _conn = mysql_conn_get()
    else:
        _conn.ping(reconnect=True)

    return _conn


def _drop() -> None:
    """Forget the connection after a failure. ⚠ Called only under the lock."""
    global _conn

    if _conn is not None:
        try:
            _conn.close()
        except Exception:
            pass

        _conn = None
