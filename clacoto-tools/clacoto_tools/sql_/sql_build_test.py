"""Tests for `sql_build`: assembling SQL values, UPDATE and INSERT — offline, no database.

The data-transfer contract is checked: `None` is `NULL`, not an empty string;
long and "spiky" content goes base64, which must decode back;
table and column names are checked at the entry; in the `UPDATE` — one
assignment per command, `COLLATE` — only where a comparison happens.
"""
import base64
import json
import re
import subprocess
import os
import sys
from pathlib import Path

import pytest

from clacoto_tools.sql_.sql_build import sql_build_insert, sql_build_update, sql_build_value

REPO = Path(__file__).resolve().parents[2]


# ————— value —————

def test_none_is_null_not_empty_string():
    """`NULL` ≠ `''`: the empty string and the absence of a value mean different things."""
    assert sql_build_value(None) == 'NULL'
    assert sql_build_value('') == "''"


def test_bool_maps_to_one_and_zero_before_int():
    """`True/False` — `1/0`, not `True`/`False`: bool is an int subclass, the order matters."""
    assert sql_build_value(True) == '1'
    assert sql_build_value(False) == '0'


def test_numbers_pass_through_as_is():
    assert sql_build_value(42) == '42'
    assert sql_build_value(-1.5) == '-1.5'


def test_short_plain_string_is_plain_literal():
    """A short clean string is read by eyes: a literal, no base64."""
    assert sql_build_value('hello') == "'hello'"
    assert sql_build_value("a" * 60) == "'" + 'a' * 60 + "'"


def test_boundary_sixtyone_chars_goes_to_base64():
    """The boundary 60: at the 61st character — `FROM_BASE64`, the file's readability does not sink in base64."""
    assert sql_build_value('a' * 61).startswith('CONVERT(FROM_BASE64(')
    assert 'USING utf8mb4)' in sql_build_value('a' * 61)


@pytest.mark.parametrize('tricky', ["it's", 'a\\b', 'line\nbreak', 'tab\there',
                                    'say "hi"', 'nul\x00here'])
def test_tricky_chars_prefer_base64_over_escaping(tricky):
    """Quotes, backslashes and breaks — base64: escaping must be done flawlessly every time."""
    assert sql_build_value(tricky).startswith('CONVERT(FROM_BASE64(')


def test_base64_decodes_back_to_the_original():
    """what is packed into `FROM_BASE64` must decode back to the original text."""
    for original in ('x' * 200, 'hello world ' * 20, 'em-dash — \U0001F600' * 10):
        sql = sql_build_value(original)
        packed = re.search(r"FROM_BASE64\('([^']+)'\)", sql).group(1)
        assert base64.b64decode(packed).decode('utf-8') == original


def test_collate_appended_for_valid_collation_name():
    out = sql_build_value('v', collate='utf8mb4_bin')
    assert out == "'v' COLLATE utf8mb4_bin"
    long_out = sql_build_value('y' * 61, collate='utf8mb4_bin')
    assert 'CONVERT(FROM_BASE64(' in long_out
    assert long_out.endswith('COLLATE utf8mb4_bin')


def test_invalid_collation_name_never_reaches_the_sql():
    """A collation name is an identifier: with junk instead of it, `COLLATE` does not appear at all."""
    assert 'COLLATE' not in sql_build_value('v', collate='bin; DROP TABLE t')
    assert 'COLLATE' not in sql_build_value('v', collate='bad name')
    assert 'COLLATE' not in sql_build_value('y' * 61, collate='')


# ————— UPDATE —————

def test_update_makes_exactly_one_assignment_per_statement():
    """One assignment per command: an error in a long value costs a field, not the row."""
    lines = sql_build_update('agents', {'note': 'ok', 'cnt': 3}, {'id': 7})
    assert len(lines) == 2
    for line in lines:
        set_part = line.split(' WHERE ')[0]
        assert set_part.count('=') == 1, line
        assert line.startswith('UPDATE `agents` SET `')
        assert line.endswith(' WHERE `id` = 7;')


def test_update_without_where_refused():
    """An `UPDATE` without a condition edits the whole table — a refusal, not a silent query."""
    with pytest.raises(ValueError):
        sql_build_update('t', {'a': 1}, {})


@pytest.mark.parametrize('bad_name', ['t; DROP', 't x', 'a`b', '', 'table!'])
def test_update_refuses_unsafe_names(bad_name):
    """An identifier is not passed by substitution — the only defence is at the entry."""
    with pytest.raises(ValueError):
        sql_build_update(bad_name, {'a': 1}, {'id': 1})
    with pytest.raises(ValueError):
        sql_build_update('t', {bad_name: 1}, {'id': 1})


def test_update_collate_lands_in_where_not_in_set():
    """`COLLATE` is needed for comparisons in `WHERE`; in writing it is redundant and harmful."""
    [line] = sql_build_update('t', {'a': 'x' * 70}, {'id': 5, 'k': 'v'},
                              collate='utf8mb4_bin')
    set_part, where_part = line.split(' WHERE ')
    assert 'COLLATE' not in set_part
    assert where_part == "`id` = 5 AND `k` = 'v' COLLATE utf8mb4_bin;"


def test_update_none_value_writes_null():
    [line] = sql_build_update('t', {'a': None}, {'id': 1})
    assert line == 'UPDATE `t` SET `a` = NULL WHERE `id` = 1;'


# ————— INSERT —————

def test_insert_makes_one_statement_per_row():
    """One command per row: an error in one record does not cancel the others."""
    lines = sql_build_insert('t', [{'a': 1, 'b': None}, {'a': 2, 'b': 'y'}])
    assert len(lines) == 2
    assert lines[0] == 'INSERT INTO `t` (`a`, `b`) VALUES (1, NULL);'
    assert lines[1] == 'INSERT INTO `t` (`a`, `b`) VALUES (2, \'y\');'


def test_insert_ignore_switches_the_verb():
    lines = sql_build_insert('t', [{'a': 1}], ignore=True)
    assert lines == ['INSERT IGNORE INTO `t` (`a`) VALUES (1);']


def test_insert_skips_empty_rows_and_missing_list():
    assert sql_build_insert('t', []) == []
    assert sql_build_insert('t', [{}]) == []
    assert sql_build_insert('t', [{'a': 1}, {}]) == \
        ['INSERT INTO `t` (`a`) VALUES (1);']
    assert sql_build_insert('t', None) == []


def test_insert_refuses_unsafe_column_name():
    with pytest.raises(ValueError):
        sql_build_insert('t', [{'a b': 1}])


def test_insert_long_value_goes_base64_inside_values():
    [line] = sql_build_insert('t', [{'blob': 'z' * 100}])
    assert 'CONVERT(FROM_BASE64(' in line and line.endswith('USING utf8mb4));')


def test_cli_insert_prints_one_line_per_row():
    res = _cli('insert', 'agents', '--values', json.dumps([{'a': 1}, {'b': None}]))
    assert res.returncode == 0, res.stderr
    lines = res.stdout.strip().splitlines()
    assert len(lines) == 2
    assert all(line.startswith('INSERT INTO `agents`') for line in lines)


def test_cli_update_without_where_fails_loudly():
    res = _cli('update', 'agents', '--values', '{"a": 1}')
    assert res.returncode != 0
    assert 'where' in (res.stderr + res.stdout).lower()


# ————— CLI —————

def _cli(*args):
    env = {**os.environ, 'PYTHONPATH': str(REPO)}    # layer: PYTHONPATH, the rest — inherited
    return subprocess.run([sys.executable, '-m', 'clacoto_tools.sql_.sql_build', *args],
                          cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
