"""`mysql_migration_pending`: what goes out to the database — the directory in a temp path, the database stood in for.

`mysql_source_ask` is substituted: no subprocess, no ssh, no live mysql. The dangerous
spots, the "goes out / will not go out" marking and the report are the module's own
logic, and we check it.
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

import clacoto.mysql_.migration.mysql_migration_pending as mod
from clacoto.mysql_.migration.mysql_migration_pending import (
    mysql_migration_pending, mysql_migration_pending_applied,
    mysql_migration_pending_format, _danger_of, main)


# ————— dangerous spots —————


@pytest.mark.parametrize('text,expected', [
    ('SELECT 1;', []),
    ('DELETE FROM `orders`;', ['DELETE FROM orders']),
    # WHERE does not cancel DELETE: naming is the module's duty, deciding is the human's
    ('DELETE FROM `orders` WHERE id = 1;', ['DELETE FROM orders']),
    ('TRUNCATE TABLE logs;', ['TRUNCATE logs — the table is wiped entirely']),
    ('truncate table logs;', ['TRUNCATE logs — the table is wiped entirely']),
    ('DROP TABLE IF EXISTS tmp;', ['DROP TABLE tmp']),
    ('DROP DATABASE legacy;', ['DROP DATABASE — the database is destroyed']),
    ('UPDATE t SET a = 1;', ['UPDATE t SET without WHERE — rewrites every row']),
    ('UPDATE t SET a = 1 WHERE id = 2;', []),
    ('ALTER TABLE t DROP COLUMN old;', ['DROP COLUMN old']),
    ('SET FOREIGN_KEY_CHECKS = 0;',
     ['FOREIGN_KEY_CHECKS = 0 — relation rules will not fire']),
])
def test_danger_named_by_code(text, expected):
    """Each marker is named once in words; an UPDATE with WHERE is clean."""
    assert _danger_of(text) == expected


def test_danger_ignores_comments():
    """A dangerous word in the explaining header is noise, not a finding: search is by code."""
    assert _danger_of('-- here was TRUNCATE TABLE x;\n/* DROP TABLE q; */\nSELECT 1;') == []


def test_danger_lookahead_stops_at_semicolon():
    """WHERE belongs to its own query only: the second one without WHERE shows separately."""
    got = _danger_of('UPDATE a SET x = 1 WHERE id < 0; UPDATE b SET y = 2;')
    assert got == ['UPDATE b SET without WHERE — rewrites every row']


def test_danger_deduped():
    """Identical findings of one file are not duplicated."""
    assert _danger_of('DELETE FROM a;\nDELETE FROM a;') == ['DELETE FROM a']


def test_applied_and_subdir_do_not_run(tmp_path):
    """Applied and subdirectory — runs=False with a clear why; the rest goes out."""
    rows = mysql_migration_pending(_catalog(tmp_path), applied=['20240101_a'])
    by_file = {r['file']: r for r in rows}
    assert by_file['20240101_a.sql']['runs'] is False
    assert by_file['20240101_a.sql']['why'] == 'already applied'
    assert by_file['20240102_b.sql']['runs'] is True
    assert by_file['20240102_b.sql']['danger'] == ['DELETE FROM t']
    deep = by_file[str(Path('local') / '20240103_seed.sql')]
    assert deep['runs'] is False and 'subdirectory local/' in deep['why']


def test_without_source_root_files_all_run(tmp_path):
    """Without a check against the database "goes out" means "lies in the root": applied ones are True too."""
    rows = mysql_migration_pending(_catalog(tmp_path))
    runs = {r['file'] for r in rows if r['runs']}
    assert runs == {'20240101_a.sql', '20240102_b.sql'}


def test_applied_read_from_source_query(monkeypatch):
    """The database state is asked by its own query; the output is cleaned of blank lines."""
    calls = []

    def fake_ask(source, sql='', **kw):
        calls.append((source, sql))
        return {'ok': True, 'out': 'a\nb \n\n', 'said': ''}

    monkeypatch.setattr(mod, 'mysql_source_ask', fake_ask)
    assert mysql_migration_pending_applied('ssh db mysql') == ['a', 'b']
    assert calls == [('ssh db mysql', 'SELECT migration_id FROM _yoyo_migration')]


def test_applied_empty_when_database_silent(monkeypatch):
    """The database did not answer — an empty list without an exception: "no applied ones are visible"."""
    monkeypatch.setattr(mod, 'mysql_source_ask',
                        lambda source, sql='', **kw: {'ok': False, 'out': '', 'said': 'nothing'})
    assert mysql_migration_pending_applied('ssh db mysql') == []


# ————— report in words —————


def test_report_counts_and_warns(tmp_path):
    """The "goes out/total" counter, dangerous spots under each migration, the danger summary."""
    rep = mysql_migration_pending_format(mysql_migration_pending(_catalog(tmp_path),
                                                                 applied=['20240101_a']))
    assert 'Migrations going out: 1 of 3.' in rep
    assert '→ 20240102_b.sql' in rep and '⚠ DELETE FROM t' in rep
    assert 'Will not go out — subdirectories (1)' in rep
    assert 'Already applied: 1.' in rep
    assert 'Dangerous spots in what goes out: 1' in rep


def test_report_without_check_says_so(tmp_path):
    """Without a database check the report must say that "goes out" is not "not applied"."""
    rep = mysql_migration_pending_format(mysql_migration_pending(_catalog(tmp_path)),
                                         checked=False)
    assert 'check against the database' in rep


def test_report_empty_catalog():
    """An empty directory — a zero counter, not silence and not a crash."""
    assert mysql_migration_pending_format([]).startswith('Migrations going out: 0 of 0.')


# ————— CLI exit code —————


def test_main_exit_codes(tmp_path, monkeypatch, capsys):
    """1 — a dangerous spot in what goes out; 0 — clean: a decision, not a printout."""
    monkeypatch.setattr(sys, 'argv', ['prog', str(_catalog(tmp_path))])
    assert main() == 1

    quiet = tmp_path / 'quiet'
    quiet.mkdir()
    (quiet / '20240101_a.sql').write_text('SELECT 1;\n', encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['prog', str(quiet)])
    capsys.readouterr()
    assert main() == 0


# ————— what goes out —————


def _catalog(tmp_path):
    """The root with two migrations and a local/ subdirectory with a one-off load."""
    (tmp_path / '20240101_a.sql').write_text('SELECT 1;\n', encoding='utf-8')
    (tmp_path / '20240102_b.sql').write_text('DELETE FROM t;\n', encoding='utf-8')
    (tmp_path / 'local').mkdir()
    (tmp_path / 'local' / '20240103_seed.sql').write_text('INSERT INTO t VALUES (1);\n',
                                                          encoding='utf-8')
    return tmp_path
