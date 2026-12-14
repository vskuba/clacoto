"""`backup_engine_test`: dump and restore — the utilities are stood in for, the file is real.

Offline strategy: `mysqldump`/`mysql` is `subprocess.run`, we substitute it and check
that the right command went out; the dump file itself (gzip) we write and read for
real in `tmp_path`. The main thing we check: the password travels in `MYSQL_PWD`, not
in the arguments (arguments are visible in `ps`), and that the driver path produces a
dump without the utilities.
"""
import gzip
import sys
from pathlib import Path
from types import SimpleNamespace

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.mysql_.backup_engine as mod

_ARGS = dict(host='db.local', port=3307, user='developer', password='super-secret',
             db='project')


# ————— dump by the standard utility —————


def test_dump_writes_gz_and_hides_password(tmp_path, monkeypatch):
    seen = _stub_run(monkeypatch, stdout=b'-- MySQL dump 10.13\n')
    path = str(tmp_path / 'dump.gz')

    mod.backup_engine_dump(path, **_ARGS)

    with gzip.open(path, 'rb') as archive:
        assert archive.read() == b'-- MySQL dump 10.13\n'
    assert seen['env']['MYSQL_PWD'] == 'super-secret'
    assert 'super-secret' not in ' '.join(seen['command'])  # the password cannot be in `ps`
    assert '--single-transaction' in seen['command']  # a snapshot without locks, the panel lives on
    assert seen['command'][0] == 'mysqldump'
    assert seen['command'][-1] == 'project'


def test_dump_failure_raises_stderr_and_writes_nothing(tmp_path, monkeypatch):
    _stub_run(monkeypatch, returncode=2, stderr=b'Access denied for user')
    path = str(tmp_path / 'dump.gz')

    with pytest.raises(RuntimeError, match='Access denied'):
        mod.backup_engine_dump(path, **_ARGS)
    assert not Path(path).exists()


# ————— dump by the driver, when the utility is not in the image —————


def test_dump_falls_back_to_pymysql(tmp_path, monkeypatch):
    def no_utility(*a, **kw):
        raise FileNotFoundError('mysqldump')

    monkeypatch.setattr(mod.subprocess, 'run', no_utility)
    monkeypatch.setattr(mod, 'logger_info', lambda *a, **kw: None)

    closed = []
    cursor = _FakeCursor([('Tables_in_project', 'users'), ('Tables_in_project', 'logs')])
    connection = _FakeConnection(cursor, closed)
    seen = {}

    def connect(**kw):
        seen.update(kw)
        return connection

    monkeypatch.setattr(mod, 'pymysql', SimpleNamespace(
        connect=connect, cursors=SimpleNamespace(DictCursor=object)))
    monkeypatch.setattr(mod, 'sql_export_tables',
                        lambda conn, tables, db='': 'EXPORT:' + ','.join(tables))
    path = str(tmp_path / 'dump.gz')

    mod.backup_engine_dump(path, **_ARGS)

    with gzip.open(path, 'rb') as archive:
        assert archive.read() == b'EXPORT:users,logs'
    assert (seen['host'], seen['port'], seen['db']) == ('db.local', 3307, 'project')
    assert closed == ['closed']  # the connection is closed even on the happy path


def test_pymysql_path_closes_connection_on_failure(tmp_path, monkeypatch):
    closed = []
    connection = _FakeConnection(_FakeCursor([]), closed)
    monkeypatch.setattr(mod, 'pymysql', SimpleNamespace(
        connect=lambda **kw: connection, cursors=SimpleNamespace(DictCursor=object)))

    def boom(*a, **kw):
        raise RuntimeError('failure')

    monkeypatch.setattr(mod, 'sql_export_tables', boom)

    with pytest.raises(RuntimeError, match='failure'):
        mod._backup_engine_dump_pymysql(str(tmp_path / 'd.gz'), **_ARGS)
    assert closed == ['closed']


# ————— restore —————


def test_restore_feeds_client_and_hides_password(tmp_path, monkeypatch):
    path = str(tmp_path / 'dump.gz')
    with gzip.open(path, 'wb') as archive:
        archive.write(b'INSERT 1;\nINSERT 2;\n')

    seen = _stub_run(monkeypatch)
    mod.backup_engine_restore(path, **_ARGS)

    assert seen['input'] == b'INSERT 1;\nINSERT 2;\n'
    assert seen['env']['MYSQL_PWD'] == 'super-secret'
    assert 'super-secret' not in ' '.join(seen['command'])
    assert seen['command'][0] == 'mysql' and seen['command'][-1] == 'project'


def test_restore_without_client_says_it_plainly(tmp_path, monkeypatch):
    def no_utility(*a, **kw):
        raise FileNotFoundError('mysql')

    monkeypatch.setattr(mod.subprocess, 'run', no_utility)
    path = str(tmp_path / 'dump.gz')
    with gzip.open(path, 'wb') as archive:
        archive.write(b'X')

    with pytest.raises(RuntimeError, match='the mysql client is not in the image'):
        mod.backup_engine_restore(path, **_ARGS)


def test_restore_error_carries_stderr(tmp_path, monkeypatch):
    _stub_run(monkeypatch, returncode=1, stderr=b'ERROR 1062: Duplicate entry')
    path = str(tmp_path / 'dump.gz')
    with gzip.open(path, 'wb') as archive:
        archive.write(b'X')

    with pytest.raises(RuntimeError, match='Duplicate entry'):
        mod.backup_engine_restore(path, **_ARGS)


# ————— helpers —————


def _stub_run(monkeypatch, returncode=0, stdout=b'', stderr=b''):
    """A stand-in for `subprocess.run`: remembers command/environment/stdin and answers anyhow."""
    seen = {}

    def run(command, **kw):
        seen.update(command=command, env=kw.get('env'), input=kw.get('input'))
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(mod.subprocess, 'run', run)

    return seen


class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql):
        assert sql == 'SHOW TABLES'

    def fetchall(self):
        return [dict([row]) for row in self._rows]  # DictCursor hands out dicts


class _FakeConnection:
    def __init__(self, cursor, closed, export_fails=False):
        self._cursor, self._closed = cursor, closed
        self._export_fails = export_fails

    def cursor(self):
        return self._cursor

    def close(self):
        self._closed.append('closed')
