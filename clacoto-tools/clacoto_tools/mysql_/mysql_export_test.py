"""`mysql_export_test`: the dump of tables by literals — the connection is substituted, we check the whole text.

Offline strategy: `connection` arrives from outside and is not needed here — we substitute
a cursor that hands out dicts. Value literals (NULL, bool into 1/0, quotes through the
driver) and the dump structure (DDL, one INSERT per table, FK boundaries) are the module's
logic, and we check it on the text.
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

import clacoto.mysql_.mysql_export as mod


# ————— value literal —————


@pytest.mark.parametrize('value, want', [
    (None, 'NULL'),
    (True, '1'),                                  # bool — before int: it is int's subclass
    (False, '0'),
    (42, '42'),
    (1.5, '1.5'),
    ("o'ne", "'o\\'ne'"),                         # the driver escapes the quote, not us
    ('plain text', "'plain text'"),
    (b'\xff\xfe', "'\ufffd\ufffd'"),              # bytes — through utf-8 with replacement
])
def test_value_literals(value, want):
    assert mod.mysql_export_value(value) == want


# ————— dump —————


def test_dump_carries_header_and_fk_guard():
    text = mod.mysql_export_tables(_Conn({'users': []}), ['users'], database='app')

    assert text.startswith('-- Backup (pymysql fallback)\n')
    assert '-- Database: app\n' in text
    assert 'SET NAMES utf8mb4;\n' in text
    assert text.index('SET FOREIGN_KEY_CHECKS = 0;') < text.index('DROP TABLE')
    assert text.rstrip().endswith('SET FOREIGN_KEY_CHECKS = 1;')


def test_dump_table_is_ddl_then_one_insert():
    rows = [{'id': 1, 'name': "o'ne"}, {'id': None, 'name': True}]
    text = mod.mysql_export_tables(_Conn({'users': rows}), ['users'])

    assert 'DROP TABLE IF EXISTS `users`;' in text
    assert 'CREATE TABLE `users` (`id` int)' in text      # the DDL comes from the database, not invented
    assert 'INSERT INTO `users` (`id`, `name`) VALUES\n' in text
    assert "  (1, 'o\\'ne'),\n  (NULL, 1);\n" in text     # one command for all rows


def test_dump_empty_table_is_ddl_only():
    text = mod.mysql_export_tables(_Conn({'users': []}), ['users'])

    assert 'INSERT INTO' not in text
    assert 'DROP TABLE IF EXISTS `users`;' in text


def test_dump_tables_follow_given_order():
    text = mod.mysql_export_tables(_Conn({'b': [], 'a': []}), ['b', 'a'])

    assert text.index('TABLE: b') < text.index('TABLE: a')


# ————— stand-in —————


class _Conn:
    """A connection with a dict cursor: the answer depends on the query, as with a live server."""

    def __init__(self, tables):
        self.tables = tables
        self.table = ''

    def cursor(self):
        return _Cur(self)


class _Cur:
    def __init__(self, conn):
        self.conn = conn
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql):
        self.conn.table = sql.split('`')[1]
        if 'CREATE' in sql:
            self.rows = [{'Table': self.conn.table,
                          'Create Table': f'CREATE TABLE `{self.conn.table}` (`id` int)'}]
        else:
            self.rows = self.conn.tables[self.conn.table]

    def fetchone(self):
        return self.rows[0]

    def fetchall(self):
        return self.rows
