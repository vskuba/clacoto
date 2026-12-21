"""Tests for `sql_align`: cross-checking INSERT/SELECT column lists within one file.

The tool judges the text of `.py` files, so the tests write fake modules into
`tmp_path` and call `sql_align` on that directory: no network, no database — pure
literal parsing. Separate tests cover what is checked silently (expressions,
different lengths), and the table filter.
"""
import pytest

from clacoto_tools.sql_.sql_align import sql_align


# ————— consistent cases: the check must stay silent —————

def test_consistent_lists_report_nothing(tmp_path):
    src = """
SAVE = 'INSERT INTO snapshot (at, price, cnt) VALUES (%s, %s, %s)'
LOAD = 'SELECT at, price, cnt FROM snapshot'
"""
    assert _scan(tmp_path, src) == []


def test_shorter_select_is_normal_reading_not_mismatch(tmp_path):
    """A `SELECT` of half the columns is a normal sub-task read, not a mismatch."""
    src = """
SAVE = 'INSERT INTO t (a, b, c) VALUES (%s, %s, %s)'
READ = 'SELECT a, b FROM t'
"""
    assert _scan(tmp_path, src) == []


def test_select_with_expressions_is_left_alone(tmp_path):
    """`COUNT(*)` and aliases are not a column list: nothing to compare, silence."""
    src = """
SAVE = 'INSERT INTO t (a, b) VALUES (%s, %s)'
STAT = 'SELECT COUNT(*), b FROM t'
"""
    assert _scan(tmp_path, src) == []


def test_subquery_inside_columns_is_not_a_column_list(tmp_path):
    """A greedy capture must not judge a list with a subquery inside."""
    src = """
SAVE = 'INSERT INTO t (a, b) VALUES (%s, %s)'
READ = 'SELECT (SELECT x FROM u), b FROM t'
"""
    assert _scan(tmp_path, src) == []


def test_function_in_values_is_not_counted_by_comma(tmp_path):
    """`now()` inside `VALUES` — the comma split lies: placeholders are not checked."""
    src = "SAVE = 'INSERT INTO t (a, b) VALUES (%s, now())'\n"
    assert _scan(tmp_path, src) == []


def test_non_utf8_files_are_skipped_without_crash(tmp_path):
    """A binary stub does not break the walk; the neighbouring good file is judged."""
    (tmp_path / 'binary.py').write_bytes(b'\xff\xfe INSERT INTO t (a) VALUES (%s) ')
    (tmp_path / 'mod.py').write_text("SAVE = 'INSERT INTO t (a, b) VALUES (%s)'\n",
                                     encoding='utf-8')
    hits = sql_align(str(tmp_path))
    assert [hit['kind'] for hit in hits] == ['placeholders']
    assert hits[0]['file'] == tmp_path / 'mod.py'


# ————— mismatches: the check must speak —————

def test_column_swapped_out_reported_missing_and_extra(tmp_path):
    """A column renamed away in the `SELECT` — both sides of the mismatch are named."""
    src = """
SAVE = 'INSERT INTO snapshot (at, price, cnt) VALUES (%s, %s, %s)'
READ = 'SELECT at, price, kind FROM snapshot'
"""
    hits = _scan(tmp_path, src)
    assert [(hit['table'], hit['kind']) for hit in hits] == \
        [('snapshot', 'missing'), ('snapshot', 'extra')]
    assert 'cnt' in hits[0]['detail'] and 'kind' in hits[1]['detail']


def test_same_columns_reordered_reported_as_order(tmp_path):
    """The same set in a different order — a silent shift of index-based reading: this is a finding."""
    src = """
SAVE = 'INSERT INTO t (a, b, c) VALUES (%s, %s, %s)'
READ = 'SELECT a, c, b FROM t'
"""
    hits = _scan(tmp_path, src)
    assert [hit['kind'] for hit in hits] == ['order']


def test_placeholder_count_mismatch_reported(tmp_path):
    """The `%s` count diverges from the column list — the query fails on a live database."""
    hits = _scan(tmp_path, "SAVE = 'INSERT INTO t (a, b) VALUES (%s)'\n")
    assert [hit['kind'] for hit in hits] == ['placeholders']
    assert hits[0]['table'] == 't'


def test_two_inserts_of_same_table_are_compared(tmp_path):
    """A second `INSERT` of the same table lost a column — a finding about it too."""
    src = """
SAVE = 'INSERT INTO t (a, b) VALUES (%s, %s)'
BACKUP = 'INSERT INTO t (a, z) VALUES (%s, %s)'
"""
    hits = _scan(tmp_path, src)
    assert [hit['kind'] for hit in hits] == ['missing', 'extra']


def test_split_literal_columns_are_joined_before_parsing(tmp_path):
    """A query glued from literals (`+` or adjacent) is judged as a whole."""
    hits = _scan(tmp_path, "SAVE = 'INSERT INTO t (a, ' + 'b) VALUES (%s)'\n")
    assert [hit['kind'] for hit in hits] == ['placeholders']
    hits = _scan(tmp_path, "SAVE = 'INSERT INTO t (a, ' 'b) VALUES (%s)'\n")
    assert [hit['kind'] for hit in hits] == ['placeholders']


def test_backticks_and_table_name_case_do_not_hide_the_pair(tmp_path):
    """Quotes and the table-name case are cosmetics: the pair still agrees."""
    src = """
SAVE = 'INSERT INTO `Snap` (`a`, `b`) VALUES (%s, %s)'
READ = 'SELECT b, a FROM snap'
"""
    hits = _scan(tmp_path, src)
    assert [(hit['table'], hit['kind']) for hit in hits] == [('snap', 'order')]


def test_table_filter_limits_findings(tmp_path):
    """`table=` keeps findings for that table only."""
    src = """
ONE = 'INSERT INTO t1 (a, b) VALUES (%s, %s)'
ONE_R = 'SELECT b, a FROM t1'
TWO = 'INSERT INTO t2 (a, b) VALUES (%s, %s)'
TWO_R = 'SELECT b, a FROM t2'
"""
    hits = _scan(tmp_path, src, table='T2')
    assert [(hit['table'], hit['kind']) for hit in hits] == [('t2', 'order')]


def test_insert_ignore_into_is_not_blind(tmp_path):
    """`INSERT IGNORE INTO` is the standard MySQL form: it must be checked, like `INSERT INTO`."""
    hits = _scan(tmp_path, "SAVE = 'INSERT IGNORE INTO t (a, b) VALUES (%s)'\n")
    assert [hit['kind'] for hit in hits] == ['placeholders']


def test_table_filter_covers_placeholder_findings(tmp_path):
    """The docstring promise — "check only this table": findings about `t2` must not appear."""
    src = """
GOOD = 'INSERT INTO t1 (a, b) VALUES (%s, %s)'
BAD = 'INSERT INTO t2 (a, b) VALUES (%s)'
"""
    hits = _scan(tmp_path, src, table='t1')
    assert [hit['table'] for hit in hits] == []


def _scan(tmp_path, src, **kwargs):
    """Fake module with queries — and the check over a one-file directory."""
    (tmp_path / 'mod.py').write_text(src, encoding='utf-8')
    return sql_align(str(tmp_path), **kwargs)
