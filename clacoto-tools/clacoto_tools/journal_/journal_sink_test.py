"""Tests for `journal_sink`: write discipline — no database, no network, no exceptions outward.

`mysql_conn_get` and `logger_info` are replaced: the plumbing behaviour is checked —
connection under a lock, ping before the write, socket forgetting after a failure and
the complaint strictly at INFO.
"""
import sys
import threading
import time
from pathlib import Path

# pytest puts this file's directory into sys.path, and `import journal_` trips over the
# sibling modules; we rearrange the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path itself

import pytest

import clacoto.journal_.journal_sink as mod
from clacoto.journal_.journal_sink import journal_sink_close, journal_sink_write


class _FakeConn:
    """A fake pymysql connection: context cursor, counters, failures by flag."""

    def __init__(self, fail_execute=False, fail_commit=False, fail_ping=False,
                 fail_close=False, gate=None, order=None, tag=''):
        self.fail_execute, self.fail_commit = fail_execute, fail_commit
        self.fail_ping, self.fail_close = fail_ping, fail_close
        self.gate, self.order, self.tag = gate, order, tag
        self.executed = []
        self.commits = 0
        self.pings = 0
        self.closes = 0

    def cursor(self):
        conn = self

        class _Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, row):
                conn.executed.append((sql, row))
                if conn.order is not None:
                    tag = threading.current_thread().name
                    conn.order.append(f'in-{tag}')
                    if conn.gate is not None:
                        conn.gate.wait(5)
                    conn.order.append(f'out-{tag}')
                if conn.fail_execute:
                    raise RuntimeError('Lost connection to MySQL server')

        return _Cursor()

    def commit(self):
        if self.fail_commit:
            raise RuntimeError('commit failed')
        self.commits += 1

    def ping(self, reconnect=True):
        self.pings += 1
        if self.fail_ping:
            raise RuntimeError('MySQL server has gone away')

    def close(self):
        self.closes += 1
        if self.fail_close:
            raise RuntimeError('close on dead socket')


@pytest.fixture
def fake_db(monkeypatch):
    """External replacements: connection from a queue of fakes, complaint into a list."""
    journal_sink_close()
    made = []
    logs = []
    queue = []

    def conn_get():
        conn = queue.pop(0) if queue else _FakeConn()
        made.append(conn)
        return conn

    monkeypatch.setattr(mod, 'mysql_conn_get', conn_get)
    monkeypatch.setattr(mod, 'logger_info', lambda msg, **kw: logs.append(msg))
    yield made, logs, queue
    journal_sink_close()


# ————— successful write —————

def test_write_success_commits_and_returns_true(fake_db):
    made, logs, queue = fake_db
    conn = _FakeConn()
    queue.append(conn)

    assert journal_sink_write('INSERT INTO j (a) VALUES (%s)', (1,)) is True
    assert conn.executed == [('INSERT INTO j (a) VALUES (%s)', (1,))]
    assert conn.commits == 1
    assert logs == []


def test_reused_connection_is_pinged_first(fake_db):
    """A nightly error must not go into a socket broken by idleness: ping before the write."""
    made, logs, queue = fake_db
    queue.append(_FakeConn())

    assert journal_sink_write('INSERT 1', ()) is True
    assert journal_sink_write('INSERT 2', ()) is True

    assert len(made) == 1               # second use goes to the same connection
    [conn] = made
    assert conn.pings == 1
    assert len(conn.executed) == 2


# ————— failed write: False, silence outward, socket forgotten —————

def test_execute_failure_returns_false_and_drops_connection(fake_db):
    made, logs, queue = fake_db
    conn = _FakeConn(fail_execute=True)
    queue.append(conn)

    assert journal_sink_write('INSERT', (1,)) is False
    assert mod._conn is None            # otherwise a broken socket would bury the journal
    assert conn.closes == 1
    assert len(logs) == 1 and logs[0].startswith('[journal]')
    assert 'did not reach the journal' in logs[0] and 'Lost connection' in logs[0]


def test_commit_failure_also_counts_as_failure(fake_db):
    made, logs, queue = fake_db
    queue.append(_FakeConn(fail_commit=True))

    assert journal_sink_write('INSERT', (1,)) is False
    assert mod._conn is None


def test_ping_failure_forces_new_connection_next_time(fake_db):
    """Ping failed — the connection is dropped; the next write creates a fresh one."""
    made, logs, queue = fake_db
    conn_a = _FakeConn()
    queue.append(conn_a)
    assert journal_sink_write('INSERT 1', ()) is True

    conn_a.fail_ping = True
    assert journal_sink_write('INSERT 2', ()) is False
    assert mod._conn is None

    queue.append(_FakeConn())
    assert journal_sink_write('INSERT 3', ()) is True
    assert len(made) == 2


def test_connection_getter_failure_never_raises(fake_db):
    """Even a failure to create a connection — `False` and a line in app.log, not an exception."""
    made, logs, queue = fake_db

    def broken():
        raise OSError('no route to mysql')

    mod.mysql_conn_get = broken        # the fixture monkeypatch restores it afterwards
    assert journal_sink_write('INSERT', (1,)) is False
    assert mod._conn is None
    assert logs and '[journal]' in logs[0]


def test_what_names_the_owner_in_complaint(fake_db):
    """Whose journal — visible from the complaint: `what` in the line prefix."""
    made, logs, queue = fake_db
    queue.append(_FakeConn(fail_execute=True))

    assert journal_sink_write('INSERT', (), what='alerts') is False
    assert logs[0].startswith('[alerts]')


# ————— close —————

def test_close_forgets_connection_and_swallows_close_error(fake_db):
    fake_db[0]
    mod._conn = _FakeConn(fail_close=True)

    journal_sink_close()
    assert mod._conn is None
    journal_sink_close()                 # without a connection — silently too


# ————— lock: writes come from different threads —————

def test_writes_from_two_threads_are_serialized(fake_db):
    """The connection is not thread-safe: while one writes, the other waits behind the lock."""
    made, logs, queue = fake_db
    gate = threading.Event()
    order = []
    queue.append(_FakeConn(gate=gate, order=order, tag='1'))
    queue.append(_FakeConn(order=order, tag='2'))

    results = {}

    def write(key):
        results[key] = journal_sink_write('INSERT', (key,))

    first = threading.Thread(target=write, args=('1',), name='1')
    first.start()
    deadline = time.monotonic() + 5
    while not order or order[0] != 'in-1':          # the first one took the connection
        assert time.monotonic() < deadline, order
        time.sleep(0.005)

    second = threading.Thread(target=write, args=('2',), name='2')
    second.start()
    second.join(1)                       # locked until release: thread alive, no write yet
    assert second.is_alive() and 'in-2' not in order

    gate.set()
    first.join(5)
    second.join(5)

    assert results == {'1': True, '2': True}
    assert order == ['in-1', 'out-1', 'in-2', 'out-2']
