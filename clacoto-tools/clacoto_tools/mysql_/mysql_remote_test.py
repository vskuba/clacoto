"""`mysql_remote_test`: a one-off query to production — ssh is substituted; we check the assembled script and the parsing.

Offline strategy: `ssh_x` is the only door outside; we substitute it with call
logging and ready answers. The "read or edit" decision, the name parsing into
the query, the path to `.env` and the TSV parsing are this module's pure
logic, and we check them by result.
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

import clacoto.mysql_.mysql_remote as mod


# ————— read or edit —————


@pytest.mark.parametrize('sql', [
    'SELECT 1', 'show tables', 'DESCRIBE t', 'desc t', 'explain select 1',
    'WITH x AS (SELECT 1) SELECT * FROM x',
    "SELECT 'a;b'",                       # `;` inside a string — one reading query
    '-- reconnaissance\nSELECT 1',               # a header comment is not a command
    'SELECT 1; SELECT 2',
])
def test_read_only_words_pass(sql):
    assert mod._mysql_remote_read_only(sql) is True


@pytest.mark.parametrize('sql', [
    '',                                     # empty — not reading: a refusal, not "empty is fine"
    'UPDATE t SET a = 1',
    'SELECT 1; DELETE FROM t',              # a reading query, and an edit inside
    'INSERT INTO t VALUES (1)',
    'LOAD DATA INFILE "x" INTO TABLE t',
])
def test_write_words_refused(sql):
    assert mod._mysql_remote_read_only(sql) is False


def test_write_guard_refuses_without_ssh(monkeypatch):
    """Without `write=True` not a word reaches the host: the call itself is a test failure."""
    def boom(*a, **kw):
        raise AssertionError('edits without write=True must not reach the host')

    monkeypatch.setattr(mod, 'ssh_x', boom)
    got = mod.mysql_remote_sql('DELETE FROM t', 'prod')

    assert got['code'] == -2 and 'write=True' in got['error'] and got['output'] == ''


def test_write_true_passes_through(monkeypatch):
    monkeypatch.setattr(mod, 'ssh_x', lambda *a, **kw: {'code': 0, 'output': 'ok', 'error': ''})

    assert mod.mysql_remote_sql('DELETE FROM t', 'prod', write=True)['output'] == 'ok'


# ————— assembling the script —————


def test_script_loads_env_on_host_and_keeps_secret_out(monkeypatch):
    """The credentials are read there: `set -a`, `. file`, the password only through the container environment."""
    seen = _capture_ssh(monkeypatch)

    mod.mysql_remote_sql('SELECT 1', 'prod', container='prod-mysql',
                         env_file='.env.prod', app_dir='~/app')
    script = '\n'.join(seen['script'])

    assert script.startswith('cd "$HOME/app"')          # the tilde is resolved outside quotes
    assert 'set -a\n. ./.env.prod\nset +a' in script
    assert 'docker exec -i -e MYSQL_PWD="$MYSQL_PASSWORD" prod-mysql mysql' in script
    assert '--default-character-set=utf8mb4' in script  # without it, Cyrillic in JSON breaks
    assert script.endswith(' -u"$MYSQL_USER" "$MYSQL_DATABASE"')
    assert seen['args'] == {'CLACOTO_SQL': 'SELECT 1'}      # SQL does not show up in argv
    assert seen['quiet'] == mod.MYSQL_REMOTE_QUIET


def test_rows_flag_switches_table_to_bare_tabs(monkeypatch):
    """`rows=True` — bare rows (`-N -B`) for parsing; without it the human sees a table."""
    seen = _capture_ssh(monkeypatch)
    mod.mysql_remote_sql('SELECT 1', 'prod', rows=True)
    assert '-N -B' in '\n'.join(seen['script']) and ' -t ' not in '\n'.join(seen['script'])

    seen = _capture_ssh(monkeypatch)
    mod.mysql_remote_sql('SELECT 1', 'prod')
    assert '-t ' in '\n'.join(seen['script']) and '-N -B' not in '\n'.join(seen['script'])


def test_sql_with_dollar_on_start_goes_untouched(monkeypatch):
    """A value starting with `$` ssh_x would have taken for a reference to the local environment."""
    seen = _capture_ssh(monkeypatch)
    mod.mysql_remote_sql('$REPLACE INTO t VALUES (1)', 'prod', write=True)

    assert seen['args']['CLACOTO_SQL'].startswith('\n')


# ————— reconnaissance —————


def test_tables_mask_is_quoted_literal(monkeypatch):
    seen = _capture_ssh(monkeypatch, answer={'code': 0, 'output': 'orders\nusers\n', 'error': ''})

    assert mod.mysql_remote_tables('prod', like="ord'er%") == ['orders', 'users']
    assert "LIKE 'order%'" in seen['sql']       # the quote out of the mask, the `%` mask alive


def test_columns_shapes_describe_rows(monkeypatch):
    seen = _capture_ssh(monkeypatch, answer={'code': 0,
                                            'output': 'id\tint\tNO\tPRI\n'
                                                      'title\tvarchar(200)\tYES\t\n'
                                                      'short\tdate\n',
                                            'error': ''})
    got = mod.mysql_remote_columns('prod', 'orders` x')

    assert got == [{'column': 'id', 'type': 'int', 'null': 'NO', 'key': 'PRI'},
                   {'column': 'title', 'type': 'varchar(200)', 'null': 'YES', 'key': ''},
                   {'column': 'short', 'type': 'date', 'null': '', 'key': ''}]
    assert seen['sql'] == 'DESCRIBE `ordersx`'  # the name into backticks, backticks out of it


def test_find_joins_table_and_column(monkeypatch):
    seen = _capture_ssh(monkeypatch, answer={'code': 0,
                                            'output': 'film\ttitle\nfilms\t\n', 'error': ''})
    got = mod.mysql_remote_find('prod', 'fil%t')

    assert got == ['film.title', 'films.']  # a hit by table name — with a dot at the end
    assert "LIKE '%filt%'" in seen['sql']   # `%` from a word is not a mask: the name goes into the query
    assert 'information_schema.COLUMNS' in seen['sql'] and 'information_schema.TABLES' in seen['sql']


def test_recon_failure_raises_not_empty(monkeypatch):
    """A silent empty answer in reconnaissance is worse than a word: the operator will think the databases are empty."""
    _capture_ssh(monkeypatch, answer={'code': 1, 'output': '', 'error': 'ERROR 2002: socket'})

    with pytest.raises(RuntimeError, match='ERROR 2002'):
        mod.mysql_remote_tables('prod')


# ————— private details one stepped on —————


@pytest.mark.parametrize('path, want', [
    ('.env', './.env'),
    ('.env.prod', './.env.prod'),            # a name starting with a dot is bare, not a relative path
    ('cfg/app.env', 'cfg/app.env'),          # with a slash POSIX searches itself
    ('a b.env', "'./a b.env'"),
])
def test_dot_makes_bare_names_relative(path, want):
    assert mod._dot(path) == want


def test_cd_expands_tilde_outside_quotes():
    assert mod._cd('~/app') == 'cd "$HOME/app"'
    assert mod._cd('/srv/app') == "cd /srv/app"
    assert mod._cd('a b') == "cd 'a b'"


def test_ident_strips_everything_not_name():
    assert mod._ident("order`orders`1-x'; DROP t--") == 'orderorders1xDROPt'


# ————— stand-ins —————


def _capture_ssh(monkeypatch, answer=None):
    """An `ssh_x` stand-in: a journal of the last call + a ready answer (success by default)."""
    seen = {'script': [], 'args': {}, 'quiet': None, 'target': None, 'sql': ''}
    answer = answer or {'code': 0, 'output': '', 'error': ''}

    def fake(target, script, *, args=None, quiet=None, **kw):
        seen.update(target=target, script=list(script), args=dict(args or {}), quiet=quiet)
        seen['sql'] = (args or {}).get('CLACOTO_SQL', '')
        return dict(answer)

    monkeypatch.setattr(mod, 'ssh_x', fake)
    return seen
