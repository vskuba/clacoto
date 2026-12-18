"""`mysql_seed_test`: bringing up a seeded database — connections are substituted, parsing and decision decide.

Offline strategy: `mysql_conn_get` is the only door into the database; we substitute it
with a factory of fake connections carrying a statement journal. Picking the latest file,
deciding "is the database empty" and counting statements — the module's logic, and that is what we check.
"""
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.mysql_.mysql_seed as mod


@pytest.fixture
def quiet(monkeypatch):
    """Logging in these tests is noise: we check decisions, not prose in the log."""
    monkeypatch.setattr(mod, 'logger_info', lambda *a, **kw: None)


# ————— parsing a seed file —————


def test_split_drops_header_and_keeps_semicolon_in_string():
    """Pins the deprecated `mysql_seed_split` door; the parser lives in `sql_split`."""
    sql = "-- dump header\nINSERT INTO t VALUES ('a;b');\nSELECT 1;\n"

    assert mod.mysql_seed_split(sql) == ["INSERT INTO t VALUES ('a;b')", 'SELECT 1']


# ————— file choice —————


def test_latest_picks_name_desc_and_ignores_junk(tmp_path):
    (tmp_path / '2024-01-01.sql').write_text('SELECT 1;', encoding='utf-8')
    (tmp_path / '2025-06-02.sql').write_text('SELECT 2;', encoding='utf-8')
    (tmp_path / 'readme.md').write_text('not sql', encoding='utf-8')

    assert Path(mod._latest(str(tmp_path))).name == '2025-06-02.sql'


def test_latest_without_files_is_empty(tmp_path):
    (tmp_path / 'readme.md').write_text('not sql', encoding='utf-8')

    assert mod._latest(str(tmp_path)) == ''                    # files exist, but not a seed
    assert mod._latest(str(tmp_path / 'no-such-dir')) == ''     # and the directory is missing


def test_dir_falls_back_to_project_root(tmp_path, monkeypatch):
    """An empty dir falls back to `<project root>/data/seeds`; an explicit dir resolves from cwd."""
    monkeypatch.setattr(mod, 'config_root_project_root', lambda: tmp_path)

    assert mod._dir('') == str(tmp_path / 'data' / 'seeds')
    assert mod._dir('seeds') == str(Path('seeds').resolve())


# ————— is the database empty —————


def test_fresh_refuses_without_probe():
    """There is no default and cannot be one: a guessed table would run a seed against a live database."""
    with pytest.raises(ValueError, match='probe_table'):
        mod._fresh('   ')


def test_fresh_count_decides(monkeypatch):
    conns = _install(monkeypatch, count=('tuple', 0))
    assert mod._fresh('users') is True

    conns = _install(monkeypatch, count=('tuple', 5))
    assert mod._fresh('users') is False
    assert 'SELECT COUNT(*) FROM `users`' in conns[0].log


def test_fresh_dict_row_too(monkeypatch):
    """A driver with a dict cursor returns a dictionary — the count is found there too."""
    _install(monkeypatch, count=('dict', 0))

    assert mod._fresh('users') is True


def test_fresh_error_means_not_fresh(monkeypatch, quiet):
    """A check error means "not empty", not "empty": a seed onto a live database would double the dictionaries."""
    def boom(sql):
        raise pymysql.err.OperationalError(1146, 'no such table')

    _install(monkeypatch, execute_boom=boom)

    assert mod._fresh('misspelled') is False


def test_fresh_closes_connection(monkeypatch):
    conns = _install(monkeypatch, count=('tuple', 0))
    mod._fresh('users')

    assert conns[0].closed                       # the pooled connection must be returned


# ————— mysql_seed_up —————


def test_up_applies_latest_when_db_is_empty(tmp_path, monkeypatch, quiet):
    (tmp_path / '02.sql').write_text('INSERT INTO a VALUES (1);\nINSERT INTO b VALUES (2);',
                                     encoding='utf-8')
    conns = _install(monkeypatch, count=('tuple', 0))

    got = mod.mysql_seed_up('users', str(tmp_path))

    assert got['applied'] and got['statements'] == 2 and got['reason'] == ''
    assert got['file'] == str(tmp_path / '02.sql')
    applied = [one for conn in conns for one in conn.log]
    assert 'SELECT COUNT(*) FROM `users`' in applied
    assert 'INSERT INTO a VALUES (1)' in applied and 'INSERT INTO b VALUES (2)' in applied
    assert conns[-1].committed and not conns[-1].rolled


def test_up_skips_populated_database(tmp_path, monkeypatch, quiet):
    (tmp_path / '02.sql').write_text('INSERT INTO a VALUES (1);', encoding='utf-8')
    conns = _install(monkeypatch, count=('dict', 40))

    got = mod.mysql_seed_up('users', str(tmp_path))

    assert got == {'applied': False, 'file': str(tmp_path / '02.sql'),
                   'statements': 0, 'reason': 'database not empty'}
    assert not any('INSERT' in one for conn in conns for one in conn.log)


def test_up_without_files_says_so(tmp_path, monkeypatch, quiet):
    _install(monkeypatch, count=('tuple', 0))

    got = mod.mysql_seed_up('users', str(tmp_path / 'empty'))

    assert got['applied'] is False and got['reason'] == 'no files'


def test_up_failure_rolls_back_whole(tmp_path, monkeypatch, quiet):
    """A half-applied seed is worse than an unapplied one: a retry no longer passes the emptiness check."""
    (tmp_path / '02.sql').write_text('INSERT INTO a VALUES (1);\nINSERT INTO b VALUES (2);',
                                     encoding='utf-8')

    def boom(sql):
        if 'INSERT INTO b' in sql:
            raise pymysql.err.IntegrityError(1062, 'duplicate')

    conns = _install(monkeypatch, count=('tuple', 0), execute_boom=boom)

    with pytest.raises(pymysql.err.IntegrityError):
        mod.mysql_seed_up('users', str(tmp_path))

    assert conns[-1].rolled and not conns[-1].committed and conns[-1].closed


@pytest.fixture(autouse=True, scope='module')
def _pymysql_modules():
    """pymysql (~21 MB RSS) at run time, not at collection: every xdist worker collects every
    file, so a collection-time import lands in all workers at once. With `--dist loadfile`
    only the worker that owns this file pays."""
    global pymysql
    import pymysql
    yield


# ————— stand-ins —————


def _install(monkeypatch, count=None, execute_boom=None):
    """A factory of fake connections: a statement journal, commit/rollback/close flags.

    Each call into the database gets a fresh connection — as in battle: `_fresh` and
    the apply hold connections separately.
    """
    conns = []

    def get():
        conns.append(_Conn(conns, count, execute_boom))
        return conns[-1]

    monkeypatch.setattr(mod, 'mysql_conn_get', get)
    return conns


class _Conn:
    def __init__(self, conns, count, execute_boom):
        self.log = []
        self.committed = self.rolled = self.closed = False
        self.count = count
        self.execute_boom = execute_boom

    def cursor(self):
        return _Cur(self)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled = True

    def close(self):
        self.closed = True


class _Cur:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql):
        self.conn.log.append(sql)
        if self.conn.execute_boom:
            self.conn.execute_boom(sql)

    def fetchone(self):
        kind, value = self.conn.count if self.conn.count else ('tuple', None)
        return {'COUNT(*)': value} if kind == 'dict' else (value,)
