"""`mysql_migration_check`: acceptance of a migrations directory — offline, no database.

Migration files live in `tmp_path`, the database state is passed as an `applied_ids`
list. `sqlparse` is the real one (it comes with yoyo): merging is checked with real
parsing, not a stand-in; the rest of the logic is plain regexes and the module's own calls.
"""
import sys
from pathlib import Path

# pytest pushes this file's directory into sys.path; unfold the paths the same way
# the layer's own modules do.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path itself

import pytest

import clacoto.mysql_.migration.mysql_migration_check as mod
from clacoto.mysql_.migration.mysql_migration_check import (
    mysql_migration_check_check, mysql_migration_split_merged,
    _brackets_inside, _one_value_for_all, _unique_on_defaulted)

# A pair of stage markers: without it any migration is a `no-stage-markers` finding.
STAGES = "SELECT 'before' AS stage;\nSELECT 'after' AS stage;\n"
# The very information_schema guard the check measures a rerun with.
GUARD = "SET @s := (SELECT COUNT(*) FROM information_schema.columns WHERE table_name = 't');\n"


def _dir(tmp_path, files):
    """A migrations directory from a {name: text} dict: files land exactly as named."""
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding='utf-8')
    return tmp_path


def _kinds(findings, name=None):
    return [f['kind'] for f in findings if name is None or f['file'] == name]


# ————— rollout order —————


def test_clean_catalog_yields_no_findings(tmp_path):
    """A clean directory — an empty answer: not a single finding on a valid file."""
    files = _dir(tmp_path, {'20240101120000_init.sql':
                            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n' + STAGES})
    assert mysql_migration_check_check(files) == []


def test_alter_before_create_is_named(tmp_path):
    """An ALTER ahead of the file that creates the table — a finding, named by file name."""
    files = _dir(tmp_path, {
        '20240101120000_alter.sql': GUARD +
            'ALTER TABLE `t` ADD COLUMN `x` INT NULL;\n' + STAGES,
        '20240102120000_create.sql':
            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n' + STAGES})
    found = mysql_migration_check_check(files)
    assert _kinds(found, '20240101120000_alter.sql') == ['alter-before-create']
    assert 'is created only in 20240102120000_create.sql' in found[0]['detail']


def test_alter_after_create_is_not_flagged(tmp_path):
    """The same set in the right order — no order finding."""
    files = _dir(tmp_path, {
        '20240101120000_create.sql':
            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n' + STAGES,
        '20240102120000_alter.sql': GUARD +
            'ALTER TABLE `t` ADD COLUMN `x` INT NULL;\n' + STAGES})
    assert 'alter-before-create' not in _kinds(mysql_migration_check_check(files))


# ————— information_schema guard —————


@pytest.mark.parametrize('body,flagged', [
    ('ALTER TABLE `t` ADD COLUMN `x` INT NULL;\n', True),
    ('CREATE TABLE `t` (`id` INT);\n', True),
    ('ALTER TABLE `t` DROP COLUMN `x`;\n', True),
    # a comment holding the word INFORMATION_SCHEMA is not a guard: it is erased before the search
    ('ALTER TABLE `t` ADD COLUMN `x` INT NULL; -- INFORMATION_SCHEMA, но в комментарии\n', True),
    ('CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n', False),
    (GUARD + 'ALTER TABLE `t` ADD COLUMN `x` INT NULL;\n', False),
])
def test_mutations_without_guard_are_flagged(tmp_path, body, flagged):
    """DDL without a guard is dangerous on a second run; with a guard — we keep quiet."""
    files = _dir(tmp_path, {'20240101120000_x.sql': body + STAGES})
    assert ('unguarded' in _kinds(mysql_migration_check_check(files))) is flagged


def test_word_in_comment_does_not_make_file_mutating(tmp_path):
    """`DROP COLUMN` in an explanatory header is not DDL: the file stays clean."""
    files = _dir(tmp_path, {'20240101120000_x.sql':
                            '-- there used to be a DROP COLUMN legacy; now data only\n'
                            'INSERT INTO `t` (`a`) VALUES (1);\n' + STAGES})
    assert 'unguarded' not in _kinds(mysql_migration_check_check(files))


# ————— Cyrillic is legal, swaps are not —————


def test_cyrillic_aliases_and_comments_are_not_findings(tmp_path):
    """`SELECT 'ДО' AS этап` and COMMENT 'этап' are the norm: 3988 false findings land here."""
    files = _dir(tmp_path, {'20240101120000_x.sql':
                            "CREATE TABLE IF NOT EXISTS `t` (`id` INT) COMMENT 'этап';\n"
                            "SELECT 'ДО' AS этап;\nSELECT 'ПОСЛЕ' AS этап;\n"})
    assert mysql_migration_check_check(files) == []


def test_cyrillic_in_alter_column_comment_is_not_mixed(tmp_path):
    """Cyrillic in a column COMMENT is muted and is not called a mixed alphabet."""
    files = _dir(tmp_path, {'20240101120000_x.sql':
                            "ALTER TABLE `t` ADD COLUMN `x` INT NULL COMMENT 'признак этапа';\n"
                            + GUARD + STAGES})
    assert 'mixed-alphabet-in-query' not in _kinds(mysql_migration_check_check(files))


def test_mixed_alphabet_substitution_is_named(tmp_path):
    """A Cyrillic `С` inside SELECT — a finding with a line number and a word."""
    files = _dir(tmp_path, {'20240101120000_x.sql':
                            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n'
                            "SELE\u0421T 1;\n" + STAGES})
    found = [f for f in mysql_migration_check_check(files)
             if f['kind'] == 'mixed-alphabet-in-query']
    assert len(found) == 1
    assert 'line 2' in found[0]['detail'] and 'SELE\u0421T' in found[0]['detail']


# ————— invisible signs —————


def test_invisible_char_in_code_is_named(tmp_path):
    """A non-breaking space in a query is named by its code point."""
    files = _dir(tmp_path, {'20240101120000_x.sql':
                            'CREATE\u00a0TABLE IF NOT EXISTS `t` (`id` INT);\n' + STAGES})
    found = [f for f in mysql_migration_check_check(files)
             if f['kind'] == 'invisible-char-in-query']
    assert len(found) == 1 and 'U+00A0' in found[0]['detail']


def test_invisible_char_inside_string_is_not_a_finding(tmp_path):
    """The same sign inside a literal — data, not syntax: no finding."""
    files = _dir(tmp_path, {'20240101120000_x.sql':
                            "SELECT 'a\u00a0b';\n"
                            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n' + STAGES})
    assert 'invisible-char-in-query' not in _kinds(mysql_migration_check_check(files))


# ————— stage markers —————


def test_missing_stage_pair_is_flagged(tmp_path):
    """One marker is not enough: a before/after pair must be in the file."""
    files = _dir(tmp_path, {'20240101120000_x.sql':
                            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n'
                            "SELECT 'before' AS stage;\n"})
    assert 'no-stage-markers' in _kinds(mysql_migration_check_check(files))


def test_russian_stage_markers_count_as_pair(tmp_path):
    """'ДО'/'ПОСЛЕ' are the same pair: no finding (measured on 78 live migrations)."""
    files = _dir(tmp_path, {'20240101120000_x.sql':
                            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n'
                            "SELECT 'ДО' AS этап;\nSELECT 'ПОСЛЕ' AS этап;\n"})
    assert 'no-stage-markers' not in _kinds(mysql_migration_check_check(files))


# ————— labels and database state —————


def test_shared_label_is_flagged_on_the_late_file(tmp_path):
    """Two files with one 14-digit label: a finding on the second, naming the first."""
    files = _dir(tmp_path, {
        '20240101120000_a.sql': 'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n' + STAGES,
        '20240101120000_b.sql': 'CREATE TABLE IF NOT EXISTS `z` (`id` INT);\n' + STAGES})
    found = [f for f in mysql_migration_check_check(files) if f['kind'] == 'shared-label']
    assert found == [{'file': '20240101120000_b.sql', 'kind': 'shared-label',
                      'detail': 'label 20240101120000 also at 20240101120000_a.sql'}]


def test_applied_state_names_rerun_and_ghost(tmp_path):
    """A file outside `_yoyo_migration` will rerun; a database id with no file shows separately."""
    files = _dir(tmp_path, {'20240101120000_a.sql':
                            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n' + STAGES})
    found = mysql_migration_check_check(files, ['ghost_id'])
    kinds = {(f['kind'], f['file']) for f in found}
    assert ('re-runs-on-start', '20240101120000_a.sql') in kinds
    assert ('applied-not-on-disk', 'ghost_id') in kinds


def test_applied_id_matching_stem_is_silent(tmp_path):
    """An id without `.sql` matches the stem: no rerun, no extra id."""
    files = _dir(tmp_path, {'20240101120000_a.sql':
                            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n' + STAGES})
    assert mysql_migration_check_check(files, ['20240101120000_a']) == []


def test_subdirectories_are_not_inspected(tmp_path):
    """yoyo does not go into subdirectories: their files take no part in acceptance."""
    files = _dir(tmp_path, {'20240101120000_a.sql':
                            'CREATE TABLE IF NOT EXISTS `t` (`id` INT);\n' + STAGES})
    (files / 'local').mkdir()
    (files / 'local' / '20240101130000_seed.sql').write_text(
        'DROP TABLE `t`;\n', encoding='utf-8')
    assert all(f['file'] == '20240101120000_a.sql'
               for f in mysql_migration_check_check(files))
    assert mysql_migration_check_check(files) == []


# ————— query merging (real sqlparse) —————


def test_split_merged_normal_file_is_clean():
    """A plain file cuts as written: no answer."""
    assert mysql_migration_split_merged('SELECT 1;\nUPDATE t SET x = 1;\n') == ''


def test_split_merged_more_pieces_is_fine():
    """Two queries on a line: sqlparse splits finer — not a trouble, quiet."""
    assert mysql_migration_split_merged('SELECT 1; SELECT 2;\n') == ''


def test_split_merged_nested_backslashes_are_named():
    """The reproduced accident: a nested REPLACE eats the boundary — a finding exists."""
    raw = ("UPDATE t SET x = REPLACE(REPLACE(x,'\\','\\\\'),'a','b');\n"
           "UPDATE t2 SET y = 1;\n")
    msg = mysql_migration_split_merged(raw)
    assert msg and 'instead of 2' in msg


def test_split_merged_without_sqlparse_is_silent(monkeypatch):
    """No parser — no answer either: acceptance does not fall on an optional dependency."""
    monkeypatch.setitem(sys.modules, 'sqlparse', None)
    assert mysql_migration_split_merged('SELECT 1;\n') == ''


def test_semicolon_inside_multiline_literal_is_not_a_statement_end():
    """A semicolon inside a value is not a boundary: a two-query file stays clean."""
    raw = ("INSERT INTO `t` (`p`) VALUES ('prompt;\nsecond line');\n"
           "UPDATE `t` SET `x` = 1;\n")
    assert mysql_migration_split_merged(raw) == ''


# ————— unique key over a defaulted column —————


@pytest.mark.parametrize('sql,expected', [
    # the 31.10.2026 accident: NOT NULL DEFAULT 0 — one value for all accumulated
    ("ALTER TABLE `t` ADD COLUMN `mid` INT NOT NULL DEFAULT 0, "
     "ADD UNIQUE KEY `u` (`mid`, `pair`);", ['mid, pair']),
    # NOT NULL without DEFAULT — one value too (the implicit type default)
    ("ALTER TABLE `t` ADD COLUMN `mid` INT NOT NULL, "
     "ADD UNIQUE KEY `u` (`mid`);", ['mid']),
    # DEFAULT NULL — the absence of a value, the key leaves the accumulated alone
    ("ALTER TABLE `t` ADD COLUMN `mid` INT NULL DEFAULT NULL, "
     "ADD UNIQUE KEY `u` (`mid`, `pair`);", []),
    # muting by a generated column with NULL — a legal trick
    ("ALTER TABLE `t` ADD COLUMN `mid` INT GENERATED ALWAYS AS "
     "(IF(`s` = 'x', `y`, NULL)) STORED, ADD UNIQUE KEY `u` (`mid`);", []),
    # the author recounted duplicates — nothing to raise
    ("ALTER TABLE `t` ADD COLUMN `mid` INT NOT NULL DEFAULT 0; "
     "SELECT `p` FROM `t` GROUP BY `p` HAVING COUNT(*) > 1; "
     "ALTER TABLE `t` ADD UNIQUE KEY `u` (`mid`);", []),
    # a key by the second column: the mine is where the NOT-NULL default is, not in the whole key
    ("ALTER TABLE `t` ADD COLUMN `mid` INT NULL DEFAULT NULL, "
     "ADD COLUMN `pair` INT NOT NULL DEFAULT 0, ADD UNIQUE KEY `u` (`pair`);",
     ['pair']),
])
def test_unique_on_defaulted_matrix(sql, expected):
    """The mine is named only on a NOT-NULL default; the three legal tricks stay quiet."""
    assert _unique_on_defaulted(sql) == expected


def test_unique_on_defaulted_surfaces_in_check(tmp_path):
    """The finding reaches directory acceptance with the production-database explanation."""
    files = _dir(tmp_path, {'20240101120000_x.sql': GUARD +
                            'ALTER TABLE `t` ADD COLUMN `mid` INT NOT NULL DEFAULT 0, '
                            'ADD UNIQUE KEY `u` (`mid`);\n' + STAGES})
    found = [f for f in mysql_migration_check_check(files)
             if f['kind'] == 'unique-on-defaulted-column']
    assert len(found) == 1 and 'mid' in found[0]['detail']


@pytest.mark.parametrize('head,one_value', [
    ('`x` INT NOT NULL', True),                      # the implicit type default — one for all
    ('`x` INT NOT NULL DEFAULT 0', True),
    ('`x` INT NULL DEFAULT NULL', False),             # NULL — the absence of a value
    ('`x` VARCHAR(10) NULL', False),                  # neither NOT NULL nor DEFAULT
    ('`x` INT NOT NULL DEFAULT NULL', True),          # NOT NULL decides, not DEFAULT
])
def test_one_value_for_all(head, one_value):
    """NOT NULL decides, not the presence of DEFAULT: see the 1062 accident in the docstring."""
    assert _one_value_for_all(head) is one_value


def test_brackets_inside_counts_nesting():
    """A functional index with its own parentheses: the return is the outer ones' content."""
    raw = "ADD UNIQUE KEY u ((IF(a='x',b,NULL)), y); rest"
    assert _brackets_inside(raw, raw.index('((')) == "(IF(a='x',b,NULL)), y"
    assert _brackets_inside('u ((a', 5) == ''       # an unclosed parenthesis — empty, not a crash
