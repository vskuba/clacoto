"""
Column collations: where the databases diverged and which query will fall over on it.

Search: column collations that diverged between databases, which query falls over on collation, collation drift of columns

A collation is set when the database is created and outlives it by years. Production,
born on MySQL 8, gets `utf8mb4_0900_ai_ci`; a database raised from an old
dump or on MariaDB — `utf8mb4_general_ci`. The data is identical, yet a query
that works there falls over here.

## How it shows up

    ERROR 1267 (HY000): Illegal mix of collations
    (utf8mb4_general_ci,IMPLICIT) and (utf8mb4_0900_ai_ci,IMPLICIT)

The message names two collations and stays silent about **which one is whose** and what to do
about it. Hence the price: a migration falls over not in production and not on one's own database, but on
a third one — exactly when it is being applied.

## ⚠ Three spots where it breaks

- **a column against a user variable** (`WHERE name = CONCAT(…, @x)`):
  `@x` carries the same "coercibility" as a column, and MySQL refuses to choose between
  them;
- **a temporary table**: it takes the **database's** collation, not the source table's, and
  a join with it falls over where an ordinary join works;
- **`UNION` of different tables**, if they were created at different times.

## ⚠ Fixing with `COLLATE` in a migration is bad

A collation name suits exactly one database, while a migration goes to all of them. Sound ways:
compare numbers (numbers have no collation), ask the database itself for the name, or
keep the value in a variable only for building the string, not for comparing.
"""
import argparse
import re
import sys
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

# What we look for in migration text: constructs that fall over on differing collations.
# ⚠ The list is incomplete by nature — it catches what has already tripped us, not everything
# possible. Grow it along the trail of live failures.
MYSQL_COLLATE_RISKS = (
    (r'=\s*CONCAT\([^)]*@\w+', 'comparing a column with CONCAT(…, @variable)'),
    (r'LIKE\s+CONCAT\([^)]*@\w+', 'LIKE with CONCAT(…, @variable)'),
    (r'CREATE\s+TEMPORARY\s+TABLE', 'a temporary table takes the collation of the '
                                    'database, not of the source table'),
    (r'\bUNION\b', 'UNION of tables created at different times'),
)


def mysql_collate_of(table: str, column: str = '', source: str = '') -> dict:
    """
    The collations of a table's columns.

    Search: collations of a table columns, what collation does this column have, column collation listing

    Args:
        table: the table.
        column: a single column; empty — all text ones.
        source: empty — one's own database; otherwise a command printing TSV
            "column<TAB>collation".

    Returns:
        `{column: collation}`.

    Raises:
        RuntimeError: the question failed.
    """
    if source:
        import subprocess

        # ⚠ `shell=True` is deliberate: `source` is an operator's command with `docker exec`
        # and ssh, where quotes run three layers deep. The string comes from one's own
        # command line, there is no foreign input here.
        got = subprocess.run(source, shell=True, capture_output=True,
                             text=True, timeout=120)
        if got.returncode:
            raise RuntimeError(f'the source did not answer: {got.stderr.strip()[:200]}')
        out = {}
        for line in got.stdout.splitlines():
            part = line.rstrip('\n').split('\t')
            if len(part) == 2 and part[1] not in ('NULL', ''):
                out[part[0]] = part[1]

        return out

    from clacoto.mysql_.mysql_query import mysql_query_run

    sql = ("SELECT COLUMN_NAME, COLLATION_NAME FROM information_schema.COLUMNS"
           " WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s"
           "   AND COLLATION_NAME IS NOT NULL")
    params = (table,)
    if column:
        sql += ' AND COLUMN_NAME = %s'
        params += (column,)

    return {row['COLUMN_NAME']: row['COLLATION_NAME']
            for row in mysql_query_run(sql, params)['rows']}


def mysql_collate_diff(left: dict, right: dict) -> list:
    """
    Columns whose collations diverged.

    Search: columns whose collations diverged, collation differences between databases, where collations stopped matching

    Returns:
        List of `(column, left, right)`; empty — no divergences.
    """
    return [(name, left.get(name, '—'), right.get(name, '—'))
            for name in sorted(set(left) | set(right))
            if left.get(name) != right.get(name)]


def mysql_collate_risks(sql_text: str) -> list:
    """
    Spots in the migration text that fall over on differing collations.

    Search: migration spots that fall on collations, queries that break on collation drift, collation risk lines of a migration

    Args:
        sql_text: the migration text.

    Returns:
        List of `(line, snippet, why it is dangerous)`.

    ⚠ We search the **code**, not the whole file: the same `UNION` in an explanatory header is
    not dangerous, yet adds as much noise as there are real findings.
    """
    body = _without_comments(sql_text)
    out = []
    for number, line in enumerate(body.splitlines(), start=1):
        for pattern, why in MYSQL_COLLATE_RISKS:
            if re.search(pattern, line, re.I):
                out.append((number, line.strip()[:70], why))

    return out


def mysql_collate_format(diff: list, risks: list, left: str = 'left',
                         right: str = 'right') -> str:
    """The report in words: how the databases diverged and what will fall over on it.

    Search: collation divergence report in words, what will fall over and where, render the collation diff
    """
    lines = []

    if diff:
        lines.append('── collations diverged')
        for name, a, b in diff:
            lines.append(f'   {name:24} {left}: {a:22} {right}: {b}')
    else:
        lines.append('── collations match')

    if risks:
        lines.append('\n── spots that fall over on differing collations')
        for number, text, why in risks:
            lines.append(f'   line {number}: {why}')
            lines.append(f'      {text}')
        if diff:
            lines.append('\n⚠ Both the divergence and the dangerous spots: the query '
                         'will fall over on one of the databases.')
    elif diff:
        lines.append('\n⚠ There is a divergence, but no dangerous spots are visible in the text. '
                     'The check is incomplete: it catches known cases, not all of them.')

    return '\n'.join(lines)


def _without_comments(text: str) -> str:
    """SQL without `--`, `#` and `/* */` comments — keeping the line numbers."""
    # A block comment is cleared with blank space of the same height: the line breaks
    # inside it must survive the edit, otherwise the file lines after it
    # shift and a person following a quoted number arrives in the wrong place.
    text = re.sub(r'/\*.*?\*/', lambda m: '\n' * m.group().count('\n'),
                  str(text), flags=re.S)

    return '\n'.join(re.sub(r'(--|#).*$', '', line) for line in text.splitlines())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Collations of columns in two databases and risky spots of a migration.')
    parser.add_argument('table', help='the table')
    parser.add_argument('--column', default='', help='a single column')
    parser.add_argument('--other', default='',
                        help='a command printing TSV "column<TAB>collation" '
                             'from the second database')
    parser.add_argument('--sql', default='',
                        help='migration file: check for dangerous constructs')
    args = parser.parse_args()

    try:
        here = mysql_collate_of(args.table, args.column)
        there = mysql_collate_of(args.table, args.column, args.other) \
            if args.other else {}
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')

    risks = mysql_collate_risks(Path(args.sql).read_text(encoding='utf-8')) \
        if args.sql else []

    if not args.other:
        for name, value in sorted(here.items()):
            print(f'  {name:24} {value}')
        if risks:
            print()
            print(mysql_collate_format([], risks))
        raise SystemExit(0)

    print(mysql_collate_format(mysql_collate_diff(there, here), risks,
                              'that database', 'this database'))
