"""`mysql_log_test`: the query journal — pure text parsing, no database needed.

Offline strategy: `mysql_log_line` and its helpers know nothing about the database —
the query text and values in, a line out. We check the text itself:
that a secret is covered by the mark, that a non-secret reached the end of the line intact, and that
the value shape (tuple/list/dict) stayed its own.
"""
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path, and `import mysql_` stumbles
# over the neighbouring `mysql_.py`; we unfold the paths the same way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import clacoto.mysql_.mysql_log as mod

MARK = mod.MYSQL_LOG_MARK


# ————— the whole line —————


def test_line_without_args_is_query_as_is():
    assert mod.mysql_log_line('SELECT 1') == '[MySQL SQL]: SELECT 1'


def test_empty_args_do_not_add_tail():
    # An empty tuple is false — there will be no `| Args:` tail, and that is deliberate.
    assert mod.mysql_log_line('SELECT 1', ()) == '[MySQL SQL]: SELECT 1'


def test_never_raises_on_weird_input():
    # The journal must print for any input: here both None and a non-string query.
    assert mod.mysql_log_line(None, None) == '[MySQL SQL]: None'
    line = mod.mysql_log_line('SELECT %s', ({'a': 1},))
    assert line.startswith('[MySQL SQL]: SELECT %s | Args: ')


# ————— secrets by column name —————


def test_set_password_masked_other_value_visible():
    line = mod.mysql_log_line('UPDATE users SET password = %s WHERE id = %s',
                              ('hunter2', 7))
    assert 'hunter2' not in line
    assert MARK in line
    assert '7' in line


def test_insert_maps_values_by_column_list():
    line = mod.mysql_log_line('INSERT INTO users (id, api_key, name) VALUES (%s, %s, %s)',
                              (5, 'tok-secret', 'bob'))
    assert 'tok-secret' not in line
    assert MARK in line
    assert "'bob'" in line


def test_insert_multirow_cycles_columns():
    # The batch `VALUES (%s,%s),(%s,%s)` — the columns repeat in a circle.
    line = mod.mysql_log_line('INSERT INTO t (id, password) VALUES (%s, %s), (%s, %s)',
                              (1, 'p1', 2, 'p2'))
    assert 'p1' not in line and 'p2' not in line
    assert line.count(MARK) == 2


def test_on_duplicate_tail_named_from_its_own_text():
    # The `%s` after `ON DUPLICATE` is not from the column list — the name comes from the text
    # right before it, and `token` is still recognized as a secret.
    line = mod.mysql_log_line('INSERT INTO t (id, name) VALUES (%s, %s)'
                              ' ON DUPLICATE KEY UPDATE token = %s',
                              (1, 'note', 'abcd'))
    assert 'abcd' not in line
    assert MARK in line


def test_dict_args_masked_by_key_name():
    safe = mod.mysql_log_args('UPDATE t SET x = 1', {'password': 'x1', 'id': 4})
    assert safe == {'password': MARK, 'id': 4}


def test_secret_column_empty_stays_empty():
    # "Did not arrive" and "not shown" are different things: an empty is not hidden.
    line = mod.mysql_log_line('UPDATE t SET password = %s WHERE id = %s', ('', 9))
    assert MARK not in line
    assert "''" in line


def test_bytes_under_secret_column_masked():
    safe = mod.mysql_log_args('INSERT INTO t (proxy_password) VALUES (%s)',
                              (b'token-bytes',))
    assert safe == (MARK,)


# ————— the content is scrubbed by the shared logging_secret rules —————


def test_url_password_scrubbed_in_ordinary_value():
    # The column is not secret, but the password in a connection string is cut by content.
    assert mod.mysql_log_args('SELECT 1', 'socks5://user:pw@host') == 'socks5://user:' + MARK + '@host'


def test_json_pair_inside_value_scrubbed():
    line = mod.mysql_log_line('UPDATE t SET config = %s',
                              ('{"api_password": "s3cr3t", "host": "h"}',))
    assert 's3cr3t' not in line
    assert MARK in line


def test_plain_values_pass_through_untouched():
    line = mod.mysql_log_line('SELECT 1 FROM t WHERE name LIKE %s AND n > %s',
                              ('a%', 5))
    assert "'a%'" in line and '5' in line and MARK not in line


def test_form_of_args_is_kept():
    assert isinstance(mod.mysql_log_args('SELECT a = %s', ('x',)), tuple)
    assert isinstance(mod.mysql_log_args('SELECT a = %s', ['x']), list)


def test_bytes_under_plain_column_stay_bytes():
    safe = mod.mysql_log_args('INSERT INTO t (data) VALUES (%s)', (b'plain',))
    assert safe == (b'plain',)


# ————— column names: secret or not —————


def test_secret_name_by_substring():
    for name in ('password', 'u.password', 'api_key', 'password_hash', '`secret`',
                 'user_token', 'auth_token'):
        assert mod.mysql_log_secret(name), name
    for name in ('login', 'note', 'title', '', None):
        assert not mod.mysql_log_secret(name), name
