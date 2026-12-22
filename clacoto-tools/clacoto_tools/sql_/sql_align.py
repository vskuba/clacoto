"""Cross-check INSERT/SELECT columns scattered across code: lists in one voice.

Search: column lists of inserts and selects in one voice, sql columns mismatch across code, added a column and missed a place
Documentation: sql_align

The living ritual "add a column to a snapshot" leaves three places where columns are
listed by hand: the `INSERT INTO t (…)` list in the saver, the `SELECT …` list in the
reader and the `%s` count in `VALUES`. Forget one — and a test reading the tuple by
index silently shifts to a neighbouring column: `row[17]` instead of a count suddenly
reads an empty range, and a data-flavoured test failure looks exactly like a real one.
The `%s` count diverges from the list length — the query fails on a live database.

## What is checked

- **within one file**, by table name: lists of **equal length** — the column set
  (missing/extra) and order (reordered); the `INSERT` list length against the number
  of values in `VALUES`;
- checked as text, not a graph: queries live in string literals, sometimes glued from
  pieces — `'INSERT INTO t (a, ' 'b) VALUES'`, so the file text is first stitched
  together (`_joined`), not parsed as a tree.

## ⚠ What is silently skipped

- **SELECTs with expressions** (`COUNT(*)`, `MAX(x)`, aliases, subqueries) — not a
  column list, nothing to compare.
- **SELECTs of another length**: `SELECT at, price` from a table where the saver
  writes five columns — a normal sub-task read, not a mismatch.
- queries built as a string in a loop or an f-string with `{…}` inside the columns:
  the list cannot be parsed — silence, not a finding.
- **cross-file** pairs: one file writes, another reads — that is a foreign contract,
  not this module.

## ⚠ This is not a schema check

`mysql_schema` compares tables with migrations; here **two lists of one table inside
the code** are compared. The tables may not exist in the database at all — no obstacle.
"""
import argparse
import re
import sys

from clacoto_tools.file_.file_walk import file_walk

# SQL pot inside python strings: quotes and concatenation are cut away before
# parsing, else `'…(a, ' 'b)…'` gives column `a` and the stub `` `b``.
SQL_ALIGN_JOIN = re.compile(r"'\s*\+?\s*'|\"\s*\+?\s*\"|'\s*'", re.S)
SQL_ALIGN_INSERT = re.compile(
    r"\binsert\s+(?:ignore\s+)?into\s+[`'\"]?(\w+)[`'\"]?\s*\((.*?)\)\s*(?:on\s+duplicate\s+key[\s\S]{0,400}?)?values\s*\((.*?)\)",
    re.I)
SQL_ALIGN_SELECT = re.compile(r"\bselect\s+([\s\S]{1,4000}?)\s+from\s+[`'\"]?(\w+)", re.I)

# A column is a bare name; everything else in the list (functions, `*`, aliases,
# `a.b`) is not a column list but expressions: nothing to compare.
SQL_ALIGN_BARE = re.compile(r'^\w+$')


def sql_align(root: str = '.', table: str = '') -> list[dict]:
    """Find column and placeholder mismatches between queries of one file.

    Search: find column and placeholder mismatches in sql, check insert select column lists of a file, scattered sql column lists check

    Args:
        root: root directory; `.py` files are judged.
        table: check only this table; empty — all found.

    Returns:
        Findings `{'file', 'table', 'kind', 'detail'}`; `kind` is `missing`,
        `extra`, `order`, `placeholders`. An empty list — the lists agree.

    ⚠ Order is checked between lists of one file, not against the schema: a column
    added to the end of the table but written into the `INSERT` in the middle is safe
    for a named query and fatal for index-based reading — that is what order catches.
    """
    findings: list[dict] = []
    for path in file_walk(root, suffixes=('.py',)):
        try:
            with open(path, encoding='utf-8') as handle:
                joined = _joined(handle.read())
        except (UnicodeDecodeError, OSError):
            continue
        inserts, selects = {}, {}
        for match in SQL_ALIGN_INSERT.finditer(joined):
            cols = _columns(match.group(2))
            if cols is None:
                continue
            name = match.group(1).lower()
            inserts.setdefault(name, []).append(cols)
            if not table or name == table.lower():  # the table filter also covers placeholders
                _count(findings, path, name, cols, match.group(3))
        for match in SQL_ALIGN_SELECT.finditer(joined):
            # The capture must not drag in foreign select/from: a greedy-to-first-
            # `from` capture also picks up a subquery — such a list is not a list.
            if re.search(r'\b(?:select|from|join)\b', match.group(1), re.I):
                continue
            cols = _columns(match.group(1))
            if cols is not None:
                selects.setdefault(match.group(2).lower(), []).append(cols)
        for name, lists in inserts.items():
            if table and name != table.lower():
                continue
            findings += _compare(path, name, lists + selects.get(name, []))
    return findings


# ── implementation details ──────────────────────────────────────────────────────

def _joined(text: str) -> str:
    """    Glued literals into one text: SQL does not have to live on one line."""
    return SQL_ALIGN_JOIN.sub(' ', text)


def _columns(chunk: str) -> list | None:
    """    A list into names; an expression inside — None (nothing to compare)."""
    items = [item.strip().strip('`').strip() for item in chunk.split(',')]
    items = [item for item in items if item]
    if not items or not all(SQL_ALIGN_BARE.match(item) for item in items):
        return None
    return items


def _count(findings: list, path: str, table: str, cols: list, values: str) -> None:
    """    List length against the number of `VALUES` values — a mismatch drops the query on the database."""
    tokens = [item.strip() for item in values.split(',') if item.strip()]
    if not tokens or any('(' in item for item in tokens):
        return  # functions with arguments — nothing to count, comma split lies
    if len(tokens) != len(cols):
        findings.append({'file': path, 'table': table, 'kind': 'placeholders',
                         'detail': f'columns {len(cols)}, values {len(tokens)}'})


def _compare(path: str, table: str, lists: list) -> list[dict]:
    """    Lists of one table of equal length — against the first: sets and order.

    Different length is a normal sub-task read: `SELECT at, price FROM …` where the
    saver writes five columns. Comparing those lists would mean shouting at every
    reader of partial selections.
    """
    out = []
    base = lists[0]
    for other in lists[1:]:
        if len(other) != len(base):
            continue
        gone = [name for name in base if name not in other]
        added = [name for name in other if name not in base]
        if gone:
            out.append({'file': path, 'table': table, 'kind': 'missing',
                        'detail': 'not in the list: ' + ', '.join(gone)})
        if added:
            out.append({'file': path, 'table': table, 'kind': 'extra',
                        'detail': 'extra in the list: ' + ', '.join(added)})
        if not gone and not added and base != other:
            out.append({'file': path, 'table': table, 'kind': 'order',
                        'detail': 'same set, different order'})
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Cross-check INSERT/SELECT column lists in code.')
    parser.add_argument('root', nargs='?', default='.', help='root directory')
    parser.add_argument('--table', default='', help='check only this table')
    args = parser.parse_args()

    hits = sql_align(args.root, table=args.table)
    if not hits:
        print('lists are consistent')
    for hit in hits:
        print(f"{hit['file']}  {hit['table']}  {hit['kind']}: {hit['detail']}")
    sys.exit(1 if hits else 0)
