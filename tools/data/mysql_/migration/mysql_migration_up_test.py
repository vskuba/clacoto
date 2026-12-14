"""`mysql_migration_up`: the apply at application start — mysql and yoyo are stood in for.

Neither a database nor yoyo: `pymysql.connect`, `get_backend`, `read_migrations` are
substituted. We check the module's decisions: address parsing, connection defaults, the
migration path from the file, surviving a `CREATE DATABASE` failure, and that the apply
goes under a lock.
"""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

# pytest slips the directory of this file into sys.path; we unfold the paths the same
# way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and tools/* on the path

import pytest

import mysql_.migration.mysql_migration_up as mod


class _Conn:
    def __init__(self, log, fail_sql=False):
        self.log, self.fail_sql = log, fail_sql

    def cursor(self):
        return _Cursor(self.log, self.fail_sql)

    def close(self):
        self.log.append(('close',))


class _Cursor:
    def __init__(self, log, fail_sql=False):
        self.log, self.fail_sql = log, fail_sql

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query):
        self.log.append(('sql', query))
        if self.fail_sql:
            raise RuntimeError('access denied')


class _Backend:
    def __init__(self, log, to_apply):
        self.log, self._to_apply = log, to_apply
        self.events = []

    def to_apply(self, migrations):
        self.log.append(('to_apply', migrations))
        return self._to_apply

    def lock(self):
        return _Lock()

    def apply_migrations(self, migrations):
        # record whether the lock was taken at the moment of the apply
        self.log.append(('apply', migrations, bool(LOCKED)))


class _Lock:
    def __enter__(self):
        LOCKED.append(True)
        return self

    def __exit__(self, *exc):
        LOCKED.pop()
        return False


LOCKED = []


def _run(monkeypatch, log, url='mysql://u:p@h:3307/appdb',
         migrations='some', to_apply='same', create_fails=False):
    """A module call with mysql/yoyo stood in: a log of calls and of journal lines."""
    LOCKED.clear()
    migs = [SimpleNamespace(path='/proj/migrations/20240101_x.sql')] \
        if migrations == 'some' else []
    backend = _Backend(log, migs if to_apply == 'same' else [])
    monkeypatch.setattr(mod, 'mysql_get_url', lambda: url)
    monkeypatch.setattr(mod, 'pymysql', type('P', (), {
        'connect': staticmethod(lambda **kw: (log.append(('connect', kw)),
                                             _Conn(log, create_fails))[1])}))
    monkeypatch.setattr(mod, 'get_backend',
                        lambda u: (log.append(('backend', u)), backend)[1])
    monkeypatch.setattr(mod, 'read_migrations',
                        lambda p: (log.append(('read_migrations', p)), migs)[1])
    logs = []
    monkeypatch.setattr(mod, 'logger_info', lambda msg, **kw: logs.append(msg))
    mod.mysql_migration_up()
    return logs


def test_database_created_before_yoyo_from_url(monkeypatch):
    """The address is parsed: the database name from the URL path, the connection by host and port."""
    log = []
    _run(monkeypatch, log)
    connect = next(t[1] for t in log if t[0] == 'connect')
    assert connect == {'host': 'h', 'user': 'u', 'password': 'p', 'port': 3307}
    sql = next(t[1] for t in log if t[0] == 'sql')
    assert 'CREATE DATABASE IF NOT EXISTS `appdb`' in sql
    # the same address goes to the yoyo backend, the order: first the database, then the backend
    assert [k for k, *_ in log] == ['connect', 'sql', 'close', 'backend',
                                    'read_migrations', 'to_apply', 'apply']


def test_connect_defaults_when_url_bare(monkeypatch):
    """A bare URL — the mysql/developer/password/3306 defaults, not a crash."""
    log = []
    _run(monkeypatch, log, url='mysql:///appdb')
    connect = next(t[1] for t in log if t[0] == 'connect')
    assert connect == {'host': 'mysql', 'user': 'developer',
                       'password': 'password', 'port': 3306}


def test_database_create_failure_is_survived(monkeypatch):
    """A CREATE DATABASE failure — a line into the log, yoyo goes its own way on."""
    log = []
    logs = _run(monkeypatch, log, create_fails=True)
    assert any('error creating the database' in m for m in logs)
    assert 'apply' in [k for k, *_ in log]        # yoyo reached the apply despite the failure
    assert 'All migrations applied successfully' in logs


def test_no_migration_files_says_so(monkeypatch):
    """The directory is empty — "No migrations found", the backend is not asked about the apply."""
    log = []
    logs = _run(monkeypatch, log, migrations='none')
    assert 'No migrations found' in logs
    assert not [k for k, *_ in log if k in ('to_apply', 'apply')]
    assert LOCKED == []


def test_all_already_applied_skips_lock(monkeypatch):
    """None new — we take no lock: it neither waits for another's apply nor hinders one."""
    log = []
    logs = _run(monkeypatch, log, to_apply='none')
    assert 'No new migrations to apply' in logs
    assert not [k for k, *_ in log if k == 'apply']
    assert LOCKED == []


def test_apply_runs_under_lock(monkeypatch):
    """The apply — under the backend's lock(), with exactly the list that to_apply returned."""
    log = []
    logs = _run(monkeypatch, log)
    to_apply = next(t[1] for t in log if t[0] == 'to_apply')
    applied, locked = next((t[1], t[2]) for t in log if t[0] == 'apply')
    assert applied == to_apply and applied
    assert locked and LOCKED == []        # the apply was under lock, by the return the lock is released
    assert 'Migrations to be applied: 1' in logs
    assert any('Applying: 20240101_x.sql' in m for m in logs)


def test_migrations_path_is_from_file_not_cwd(monkeypatch, tmp_path):
    """The migration path counts from the file: changing cwd does not move it."""
    log = []
    monkeypatch.chdir(tmp_path)
    _run(monkeypatch, log)
    got = next(t[1] for t in log if t[0] == 'read_migrations')
    expected = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(mod.__file__)),
                                            '..', '..', '..', 'migrations'))
    assert got == expected
    # and this is exactly the `migrations` directory three levels up from the module file
    assert Path(got) == Path(mod.__file__).resolve().parents[3] / 'migrations'
