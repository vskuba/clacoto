"""`mysql_query_test`: one-off query to the database — the connection is substituted, everything else is own.

Offline strategy: `pymysql.connect` and the route are stand-ins; while the parsing "is it a
read-only query", the address assembly from `.env` keys, the output formatting and the waiting
for a change — the module's pure logic, and that is what we check by the result.
"""
import contextlib
import csv as _csv_mod
import json
import subprocess
import os
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

import clacoto.mysql_.mysql_query as mod


# ————— a read-only query —————


@pytest.mark.parametrize('sql,expected', [
    ('SELECT 1', True),
    ('  select now()', True),
    ('SHOW TABLES', True),
    ('WITH x AS (SELECT 1) SELECT * FROM x', True),
    # A semicolon inside a string is not a separator: otherwise an honest reader
    # gets refused as "changes data".
    ("SELECT * FROM t WHERE output LIKE '%;%'", True),
    ('-- comment\nSELECT 1', True),
    ('SELECT 1; SELECT 2', True),
    ('SELECT 1; UPDATE t SET a = 1', False),
    ('UPDATE t SET a = 1', False),
    ('', False),
    ('# comment only', False),
])
def test_read_only(sql, expected):
    assert mod.mysql_query_read_only(sql) is expected


# ————— the address: own database and profile —————


def test_target_own_base_from_env(monkeypatch):
    monkeypatch.setattr(mod, 'mysql_host_address', lambda root='': ('db-box', 3307))
    _env(monkeypatch, {'MYSQL_DATABASE': 'project'})

    assert mod.mysql_query_target() == {'host': 'db-box', 'port': 3307,
                                        'user': 'developer', 'password': '',
                                        'database': 'project', 'ssl': False, 'wireguard': ''}


def test_target_profile_reads_prefixed_keys(monkeypatch):
    roots = []
    _env(monkeypatch, {'MYSQL_STAGING_HOST': 'remote.db', 'MYSQL_STAGING_PORT': '3307',
                       'MYSQL_STAGING_USER': 'su', 'MYSQL_STAGING_SSL': 'require',
                       'MYSQL_STAGING_WIREGUARD': 'stage.conf'}, roots=roots)

    got = mod.mysql_query_target(profile='staging')

    assert got['host'] == 'remote.db' and got['port'] == 3307 and got['ssl'] is True
    assert got['wireguard'] == 'stage.conf'
    assert set(roots) == {'.'}  # the profile keys come from the current directory, not from a neighbour


def test_target_profile_without_host_raises(monkeypatch):
    _env(monkeypatch, {})
    with pytest.raises(RuntimeError, match='profile stage is not set.*MYSQL_STAGE_HOST'):
        mod.mysql_query_target(profile='stage')


# ————— the route —————


def test_route_direct_when_answers(monkeypatch):
    monkeypatch.setattr(mod, 'mysql_host_reachable', lambda *a, **kw: True)

    with mod.mysql_query_route(_target()) as (host, port):
        assert (host, port) == ('db', 3306)


def test_route_silent_about_vpn_when_silent_address(monkeypatch):
    monkeypatch.setattr(mod, 'mysql_host_reachable', lambda *a, **kw: False)

    with pytest.raises(RuntimeError, match='does not answer — is the VPN up?'):
        with mod.mysql_query_route(_target()):
            pass


def test_route_raises_own_tunnel_when_wireguard_down(monkeypatch):
    seen = []
    monkeypatch.setattr(mod, 'net_wireguard_up', lambda: False)

    @contextlib.contextmanager
    def tcp(cfg, host, port):
        seen.append((cfg, host, port))
        yield '127.0.0.1', 55555

    monkeypatch.setattr(mod, 'net_wireguard_tcp', tcp)

    with mod.mysql_query_route(_target(wireguard='stage.conf')) as route:
        assert route == ('127.0.0.1', 55555)
    assert seen == [('stage.conf', 'db', 3306)]


def test_route_skips_tunnel_when_system_wireguard_up(monkeypatch):
    # The same key twice would tear both of them — with wg0 up we go directly.
    monkeypatch.setattr(mod, 'net_wireguard_up', lambda: True)

    def no_tunnel(*a, **kw):
        raise AssertionError('the tunnel is not needed')

    monkeypatch.setattr(mod, 'net_wireguard_tcp', no_tunnel)
    monkeypatch.setattr(mod, 'mysql_host_reachable', lambda *a, **kw: True)

    with mod.mysql_query_route(_target(wireguard='stage.conf')) as route:
        assert route == ('db', 3306)


# ————— execution —————


def test_run_returns_columns_rows_and_closes(monkeypatch):
    connection = _connection(rows=[{'id': 1, 'name': 'hello'.encode()}], description=[('id',), ('name',)])
    seen = _run_sensors(monkeypatch, connection)

    got = mod.mysql_query_run('SELECT * FROM t', (5,))

    assert got == {'columns': ['id', 'name'], 'rows': [{'id': 1, 'name': 'hello'}],
                   'affected': 2}
    assert seen['connect']['autocommit'] is True
    assert seen['connect']['database'] == 'project'
    assert seen['connect']['ssl'] is None
    assert seen['connect']['connect_timeout'] == 10
    assert connection.closed == ['closed']


def test_run_overrides_and_ssl(monkeypatch):
    seen = _run_sensors(monkeypatch, _connection(), ssl=True)
    mod.mysql_query_run('SELECT 1', database='other')

    assert seen['connect']['database'] == 'other'
    assert seen['connect']['ssl'] == {'check_hostname': False}  # TLS without certificate verification


def test_run_sends_none_for_empty_params(monkeypatch):
    connection = _connection()
    _run_sensors(monkeypatch, connection)
    mod.mysql_query_run('SELECT 1')

    assert connection.executed == [('SELECT 1', None)]


def test_run_limit_cuts_rows(monkeypatch):
    _run_sensors(monkeypatch, _connection(rows=[{'id': 1}, {'id': 2}, {'id': 3}],
                                          description=[('id',)]))
    assert len(mod.mysql_query_run('SELECT 1', limit=2)['rows']) == 2


def test_run_write_query_has_no_rows(monkeypatch):
    connection = _connection(description=None, affected=7)
    _run_sensors(monkeypatch, connection)

    got = mod.mysql_query_run('UPDATE t SET a = 1')

    assert got == {'columns': [], 'rows': [], 'affected': 7}


def test_run_connection_refused_says_not_let_in(monkeypatch):
    def refuse(**kw):
        raise pymysql.err.OperationalError(1045, 'Access denied')

    _run_sensors(monkeypatch, _connection(), connect=refuse)

    with pytest.raises(RuntimeError, match=r'Database db:3306 did not admit: .*Access denied'):
        mod.mysql_query_run('SELECT 1')


def test_run_rejected_query_closes_connection(monkeypatch):
    connection = _connection(fail='1064 syntax error')
    _run_sensors(monkeypatch, connection)

    with pytest.raises(RuntimeError, match='Query rejected'):
        mod.mysql_query_run('SELCT 1')
    assert connection.closed == ['closed']


# ————— waiting for a change —————


def test_await_refuses_write_query():
    with pytest.raises(RuntimeError, match='await is only for a read-only'):
        mod.mysql_query_await('UPDATE t SET a = 1')


def test_await_returns_when_value_moves(monkeypatch):
    _clock(monkeypatch)
    answers = [{'columns': ['m'], 'rows': [{'m': 1}]}, {'columns': ['m'], 'rows': [{'m': 2}]}]
    monkeypatch.setattr(mod, 'mysql_query_run', lambda *a, **kw: answers.pop(0))

    got = mod.mysql_query_await('SELECT MAX(id) AS m FROM t', after='1')

    assert got['ok'] is True and got['value'] == '2' and got['rounds'] == 2


def test_await_sets_baseline_from_first_poll(monkeypatch):
    _clock(monkeypatch)
    answers = [{'columns': ['m'], 'rows': [{'m': 10}]}, {'columns': ['m'], 'rows': [{'m': 11}]}]
    monkeypatch.setattr(mod, 'mysql_query_run', lambda *a, **kw: answers.pop(0))

    assert mod.mysql_query_await('SELECT MAX(id) AS m FROM t')['baseline'] == '10'


def test_await_timeout_is_error_value_not_exception(monkeypatch):
    clock = _clock(monkeypatch)
    monkeypatch.setattr(mod, 'mysql_query_run',
                        lambda *a, **kw: {'columns': ['m'], 'rows': [{'m': 5}]})

    got = mod.mysql_query_await('SELECT MAX(id) AS m FROM t', after='5', timeout=5, interval=1)

    assert got['ok'] is False
    assert got['error'] == 'no change in 5s'
    assert got['rounds'] == 6 and clock.now == 5  # the sleeps do not burn the context in vain


# ————— showing the result —————


def test_format_table_pads_and_counts():
    result = {'columns': ['id', 'name'],
              'rows': [{'id': 1, 'name': 'one\ntwo'}, {'id': 22, 'name': None}]}
    out = mod.mysql_query_format(result)
    lines = out.splitlines()

    assert lines[1] == '--  -------'
    assert lines[2] == '1   one two'  # a line break does not break the grid
    assert lines[3].rstrip() == '22'  # None — an empty cell
    assert lines[4] == '(rows: 2)'


def test_format_without_columns_reports_affected():
    assert mod.mysql_query_format({'columns': [], 'rows': [], 'affected': 7}) == 'rows changed: 7'


def test_format_json_roundtrip_cyrillic():
    result = {'columns': ['name'], 'rows': [{'name': 'hello'}]}

    assert json.loads(mod.mysql_query_format(result, style='json')) == [{'name': 'hello'}]


def test_format_csv_quotes_only_when_needed():
    result = {'columns': ['a', 'b'], 'rows': [{'a': 'plain', 'b': 'said "hello, world"'}]}
    out = mod.mysql_query_format(result, style='csv')

    assert out.splitlines()[0] == 'a,b'
    assert _csv_mod.reader([out.splitlines()[1]]).__next__() == ['plain', 'said "hello, world"']


def test_cell_caps_at_column_width():
    assert len(mod._cell('x' * 200)) == mod.MYSQL_QUERY_CELL_WIDTH
    assert mod._cell('x' * mod.MYSQL_QUERY_CELL_WIDTH) == 'x' * mod.MYSQL_QUERY_CELL_WIDTH


def test_row_json_safe_stringifies_exotic():
    row = {'d': datetime(2026, 2, 5, 9, 30), 'n': Decimal('1.50'),
           'b': 'yes'.encode(), 'i': None}

    assert mod._row_json_safe(row) == {'d': '2026-02-05 09:30:00', 'n': '1.50',
                                       'b': 'yes', 'i': None}


# ————— running it as a program —————


def test_cli_help_exits_zero():
    root = str(Path(__file__).resolve().parents[3])
    got = subprocess.run([sys.executable, '-m', 'clacoto.mysql_.mysql_query', '--help'],
                         cwd=root, env={**os.environ, 'PYTHONPATH': root},
                         capture_output=True, text=True, timeout=60)
    assert got.returncode == 0 and 'usage' in got.stdout.lower()


@pytest.fixture(autouse=True, scope='module')
def _pymysql_modules():
    """pymysql (~21 MB RSS) at run time, not at collection: every xdist worker collects every
    file, so a collection-time import lands in all workers at once. With `--dist loadfile`
    only the worker that owns this file pays."""
    global pymysql
    import pymysql
    yield


# ————— helpers —————


def _target(**over):
    return {'host': 'db', 'port': 3306, 'user': 'u', 'password': 'p',
            'database': 'project', 'ssl': False, 'wireguard': '', **over}


def _env(monkeypatch, values, roots=None):
    def setting(key, default='', root=''):
        if roots is not None:
            roots.append(root)
        return values.get(key, default)

    monkeypatch.setattr(mod, 'config_setting', setting)


def _connection(rows=(), description=(), affected=2, fail=''):
    return _Conn(rows, list(description or ()), affected, fail)


def _run_sensors(monkeypatch, connection, connect=None, ssl=False):
    """Stubs of the connection and the route; returns the log of `connect` arguments."""
    seen = {}
    _target_patch = _target(ssl=ssl)

    def fake_connect(**kw):
        seen.update(connect=kw)
        if connect:
            return connect(**kw)
        return connection

    monkeypatch.setattr(mod, 'pymysql', SimpleNamespace(
        connect=fake_connect, Error=pymysql.Error,
        cursors=SimpleNamespace(DictCursor='dict')))
    monkeypatch.setattr(mod, 'mysql_query_target', lambda *a, **kw: _target_patch)

    @contextlib.contextmanager
    def fake_route(target):
        yield 'db', 3306

    monkeypatch.setattr(mod, 'mysql_query_route', fake_route)

    return seen


class _Conn:
    def __init__(self, rows, description, affected, fail=''):
        self._state = (list(rows), description or None, affected, fail)
        self.closed = []
        self.executed = []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self._state[3]:
            raise pymysql.err.ProgrammingError(self._state[3])
        return self._state[2]

    def fetchall(self):
        return self._state[0]

    @property
    def description(self):
        return self._state[1]

    def close(self):
        self.closed.append('closed')


def _clock(monkeypatch):
    """Time on demand: the await tests count in pseudo-seconds, not on the wall clock."""
    clock = _FakeTime()
    monkeypatch.setattr(mod, 'time', clock)
    return clock


class _FakeTime:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
