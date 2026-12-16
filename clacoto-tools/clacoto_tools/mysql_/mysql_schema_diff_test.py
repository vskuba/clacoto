"""`mysql_schema_diff_test`: comparing two schemas — the database is substituted, the comparison and report are pure.

Offline strategy: `mysql_source_rows` is the only door; the snapshot is assembled from
ready TSV lines. The order of heavy findings, field by field, empty values as
`—` and the report in words — this module's logic, and that is what we check.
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

import clacoto.mysql_.mysql_schema_diff as mod


# ————— comparison: absence and field divergence —————


def test_same_schema_is_empty():
    one = {'columns': {'t.a': _col('int')}}
    assert mod.mysql_schema_diff(one, one) == []


def test_missing_column_reported_with_sides():
    found = mod.mysql_schema_diff({'columns': {'t.a': _col('int')}},
                                  {'columns': {}})

    assert found == [{'kind': 'columns', 'what': 'missing', 'where': 't.a',
                      'left': 'present', 'right': 'missing'}]


def test_every_field_of_columns_becomes_own_finding():
    left = {'columns': {'t.a': _col('int', 'utf8mb4_general_ci', 'NO',
                                    '0', 'on update CURRENT_TIMESTAMP')}}
    right = {'columns': {'t.a': _col('bigint', 'utf8mb4_0900_ai_ci', 'YES',
                                     'NULL', '')}}

    found = mod.mysql_schema_diff(left, right)

    assert [(one['what'], one['where']) for one in found] == [
        ('type', 't.a'), ('collation', 't.a'), ('null', 't.a'),
        ('default', 't.a'), ('extra', 't.a')]
    assert found[1]['left'] == 'utf8mb4_general_ci'       # the collation is visible as a field, not as a guess


def test_heavy_findings_sort_first():
    """A missing column breaks the query, a missing index only slows down — the order matters."""
    left = {'columns': {'z.a': _col('int')}, 'indexes': {'z.ix': ('a', '0')}}
    right = {'columns': {'z.a': _col('bigint')}, 'indexes': {}}

    found = mod.mysql_schema_diff(left, right)

    assert [one['what'] for one in found] == ['missing', 'type']


def test_indexes_and_keys_kinds():
    left = {'indexes': {'t.ix': ('a,b', '0')}, 'keys': {'t.fk': ('a → u.id', 'RESTRICT')}}
    right = {'indexes': {'t.ix': ('a', '1')}, 'keys': {'t.fk': ('a → u.id', 'CASCADE')}}

    found = mod.mysql_schema_diff(left, right)

    assert [(one['kind'], one['what']) for one in found] == \
        [('indexes', 'columns'), ('indexes', 'non-unique'), ('keys', 'rules')]


def test_empty_value_renders_as_dash():
    left = {'columns': {'t.a': _col('varchar(8)', '')}}
    right = {'columns': {'t.a': _col('varchar(8)', 'utf8mb4_bin')}}

    assert mod.mysql_schema_diff(left, right)[0]['left'] == '—'


# ————— snapshot: parsing the database answer —————


def test_read_groups_rows_by_name(monkeypatch):
    def fake_rows(source, sql, what='', **kw):
        if 'COLUMNS' in sql.upper():
            return [('t.a', 'int', '', 'NO', '—', ''), ('t.b', 'varchar(20)',
                                                        'utf8mb4_bin', 'YES', 'NULL', '')]
        return []

    monkeypatch.setattr(mod, 'mysql_source_rows', fake_rows)
    got = mod.mysql_schema_diff_read('docker exec -i db mysql -N base')

    assert got['columns']['t.a'] == ('int', '', 'NO', '—', '')
    assert len(got['columns']['t.b']) == 5 and got['columns']['t.b'][1] == 'utf8mb4_bin'
    assert set(got) == set(mod.MYSQL_SCHEMA_DIFF_SQL)


def test_read_propagates_refusal(monkeypatch):
    """An empty snapshot would compare against a full one and declare production has nothing."""
    def boom(*a, **kw):
        raise RuntimeError('ssh: port closed')

    monkeypatch.setattr(mod, 'mysql_source_rows', boom)

    with pytest.raises(RuntimeError, match='port closed'):
        mod.mysql_schema_diff_read('ssh prod mysql')


# ————— the report —————


def test_format_empty_says_same():
    assert mod.mysql_schema_diff_format([]) == 'The database layouts match.'


def test_format_counts_breaking_and_shows_tail():
    found = [{'kind': 'columns', 'what': 'missing', 'where': f't.c{i}',
              'left': 'present', 'right': 'missing'} for i in range(5)]
    found.append({'kind': 'indexes', 'what': 'columns', 'where': 't.ix',
                  'left': 'a', 'right': 'a,b'})

    said = mod.mysql_schema_diff_format(found, show=3)

    assert 'Divergences: 6' in said and 'query-breaking: 5' in said
    assert '── columns' in said
    assert 'and 3 more' in said                       # the ceiling plus an honest tail


def test_format_line_carries_both_values():
    said = mod.mysql_schema_diff_format(
        [{'kind': 'columns', 'what': 'collation', 'where': 't.title',
          'left': 'utf8mb4_general_ci', 'right': 'utf8mb4_0900_ai_ci'}])

    assert 'collation' in said and 't.title' in said
    assert 'utf8mb4_general_ci │ utf8mb4_0900_ai_ci' in said


def _col(type_, collation='', nullable='NO', default='—', extra=''):
    return (type_, collation, nullable, default, extra)
