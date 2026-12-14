"""`mysql_migration_seed`: laying the seed into an INSERT IGNORE — pure logic, without a database.

Duplicates, order, escaping and an honest row count — the module's contract is
entirely textual; `sql` is compared line by line so a regression in quoting shows.
"""
import sys
from pathlib import Path

# pytest slips the directory of this file into sys.path; we unfold the paths the same
# way the layer modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

import pytest

from clacoto.mysql_.migration.mysql_migration_seed import mysql_migration_seed


def test_scalar_rows_keep_order_and_custom_column():
    """Scalars — one column in order; column is set by a name from the schema."""
    got = mysql_migration_seed(['street', 'garden'], 'places', column='name')
    assert got['sql'] == ("INSERT IGNORE INTO `places` (`name`) VALUES\n"
                          "('street'),\n('garden');")
    assert (got['before'], got['after'], got['columns']) == (2, 2, ['name'])


def test_duplicates_collapse_with_counter():
    """A duplicate word in the dictionary does not travel to the database as a duplicate: before-after is the check."""
    got = mysql_migration_seed(['studio', 'studio', 'street'], 'words')
    assert got['sql'] == ("INSERT IGNORE INTO `words` (`word`) VALUES\n"
                          "('studio'),\n('street');")
    assert (got['before'], got['after']) == (3, 2)


def test_dict_rows_columns_from_first_row():
    """Dicts: the columns are the first row's keys, the key order equals the column order."""
    got = mysql_migration_seed([{'word': 'garden', 'kind': 'park'},
                                {'word': 'garden', 'kind': 'park'},   # a duplicate — will collapse
                                {'word': 'house', 'kind': None}], 'objects')
    assert got['columns'] == ['word', 'kind']
    assert got['sql'] == ("INSERT IGNORE INTO `objects` (`word`, `kind`) VALUES\n"
                          "('garden', 'park'),\n('house', NULL);")
    assert (got['before'], got['after']) == (3, 2)


@pytest.mark.parametrize('value,literal', [
    ("d'on", "'d''on'"),          # the apostrophe doubles
    ('a\\b', "'a\\\\b'"),         # the backslash doubles too
    (None, 'NULL'),
    (True, '1'),                  # bool resolves before int: not `True` into the text
    (False, '0'),
    (5, '5'),
    (1.5, '1.5'),
    (42, '42'),
])
def test_literals(value, literal):
    """Each scalar into a MySQL literal: quotes doubled, None becomes NULL."""
    got = mysql_migration_seed([value], 't')
    assert got['sql'].endswith(f'VALUES\n({literal});')


def test_empty_rows_yield_no_statement():
    """Empty — an empty string, not an `INSERT ... VALUES;` with a syntax error."""
    assert mysql_migration_seed([], 't') == {'sql': '', 'before': 0, 'after': 0,
                                             'columns': ['word']}
    assert mysql_migration_seed(None, 't')['sql'] == ''


def test_scalar_and_dict_dedup_are_same_key_path():
    """The same tuple of values — once, whether as a scalar or as a dict."""
    assert mysql_migration_seed(['a', 'a', 'b'], 't')['after'] == 2
    assert mysql_migration_seed([{'word': 'a'}, {'word': 'a'}, {'word': 'b'}],
                                't')['after'] == 2
