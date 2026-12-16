"""
How the layout of one database differs from another: columns, types, collations, indexes, links.

Search: schema diff of two databases, why a query works here and dies there, columns indexes and links compared

"Works locally, falls over in production" — this is almost always a schema divergence, and
hunting it by eye is expensive: these databases hold close to a thousand columns. The tool asks
`information_schema` of both and shows the difference.

    PYTHONPATH=.clacoto/core python -m mysql_.mysql_schema_diff \\
      --left  "docker exec -i db mysql -N base" \\
      --right "ssh prod 'docker exec -i db mysql -N base'"

## ⚠⚠ Collations — not a formatting trifle, but a cause of failures

Today's price of the question: production has `utf8mb4_0900_ai_ci`, locally
`utf8mb4_general_ci`. A migration that passed locally twice fell over on a copy of production
with `Illegal mix of collations` — and would fall over on live production. The reason is subtle:
**string literals** are coerced to the column's collation, while **user
variables** are not — theirs is "implicit". So the divergence is visible only where
a variable is compared with a column.

Hence collations here are a first-class finding, on par with a missing
column, not a footnote.

## What is compared

| Kind | Why it breaks |
|-----|-------------------|
| `missing column` | the query falls over with `Unknown column` |
| `type` | `int` against `bigint` — quiet truncation on large numbers |
| `collation` | `Illegal mix of collations` where a variable is compared |
| `null` | `NOT NULL` without a default in production — the insert falls over |
| `default` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` handed every row the time of `ALTER` |
| `missing index` | the query works but with a full scan — it is found under load |
| `link` | different `ON DELETE` — orphan rows or a cascade nobody expected |

⚠ `missing table` is not made a separate kind: no table — no
columns of it either, and those will speak for themselves. A separate line would double the report.

## ⚠ The "left" side is yours, the "right" one is where deploys go

The order matters only for reading the report: "here it is, there it is not" reads as
"it will leave and break". Swap the sides — the same list reads the other way round.
"""
import sys

from pathlib import Path

# The file is also run by path. Then the file's directory sits first on the path, and `import mysql_`
# finds the neighbouring module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

from clacoto.mysql_.mysql_source import mysql_source_rows

# What is taken off the database. ⚠⚠ One query per kind, not one for everything: a `UNION` would
# merge columns with indexes into one flat table, and parsing would become guessing.
#
# ⚠ `TABLE_SCHEMA = DATABASE()` — the database is taken from the `source` command itself, not
# by an argument: the command already carries the database name, and a second spelling would diverge.
MYSQL_SCHEMA_DIFF_SQL = {
    'columns': """
        SELECT CONCAT(TABLE_NAME, '.', COLUMN_NAME), COLUMN_TYPE,
               COALESCE(COLLATION_NAME, ''), IS_NULLABLE,
               COALESCE(COLUMN_DEFAULT, '—'), EXTRA
          FROM information_schema.COLUMNS
         WHERE TABLE_SCHEMA = DATABASE()
         ORDER BY TABLE_NAME, COLUMN_NAME""",
    'indexes': """
        SELECT CONCAT(TABLE_NAME, '.', INDEX_NAME),
               GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX),
               MAX(NON_UNIQUE)
          FROM information_schema.STATISTICS
         WHERE TABLE_SCHEMA = DATABASE()
         GROUP BY TABLE_NAME, INDEX_NAME
         ORDER BY TABLE_NAME, INDEX_NAME""",
    'keys': """
        SELECT CONCAT(k.TABLE_NAME, '.', k.CONSTRAINT_NAME),
               CONCAT(k.COLUMN_NAME, ' → ', k.REFERENCED_TABLE_NAME, '.',
                      k.REFERENCED_COLUMN_NAME),
               CONCAT(r.DELETE_RULE, '/', r.UPDATE_RULE)
          FROM information_schema.KEY_COLUMN_USAGE k
          JOIN information_schema.REFERENTIAL_CONSTRAINTS r
            ON r.CONSTRAINT_NAME = k.CONSTRAINT_NAME
           AND r.CONSTRAINT_SCHEMA = k.TABLE_SCHEMA
         WHERE k.TABLE_SCHEMA = DATABASE()
           AND k.REFERENCED_TABLE_NAME IS NOT NULL
         ORDER BY k.TABLE_NAME, k.CONSTRAINT_NAME""",
}

# Snapshot fields by kind — the findings are named by them too.
MYSQL_SCHEMA_DIFF_FIELDS = {
    'columns': ('type', 'collation', 'null', 'default', 'extra'),
    'indexes': ('columns', 'non-unique'),
    'keys': ('references', 'rules'),
}

# Kinds of findings that need attention first: they break the query rather than
# slow it down. ⚠ The report order is set by this list.
MYSQL_SCHEMA_DIFF_HEAVY = ('missing', 'type', 'collation', 'null')


def mysql_schema_diff(left, right) -> list[dict]:
    """Compare the schemas of two databases: columns, types, collations, indexes, links.

    Search: compare two database schemas, columns types collations indexes diffs, how do these databases differ

    Args:
        left: a snapshot from `mysql_schema_diff_read` — your side.
        right: a snapshot of the other database — the one deploys go to.

    Returns:
        list[dict]: records `{kind, what, where, left, right}` — the kind (`columns`,
        `indexes`, `keys`), what diverged (`missing`, `type`, `collation`…), the place and both
        values. Empty — the layouts match.

    ⚠ Heavy findings come first (`MYSQL_SCHEMA_DIFF_HEAVY`): a missing
    column and a differing collation break the query, while a missing index only slows it.
    """
    out = []

    for kind, fields in MYSQL_SCHEMA_DIFF_FIELDS.items():
        here, there = left.get(kind, {}), right.get(kind, {})

        for name in sorted(set(here) | set(there)):
            if name not in there:
                out.append(_note(kind, 'missing', name, 'present', 'missing'))
                continue
            if name not in here:
                out.append(_note(kind, 'missing', name, 'missing', 'present'))
                continue

            for index, field in enumerate(fields):
                was, now = here[name][index], there[name][index]
                if was != now:
                    out.append(_note(kind, field, name, was, now))

    heavy = {one: index for index, one in enumerate(MYSQL_SCHEMA_DIFF_HEAVY)}

    return sorted(out, key=lambda one: (heavy.get(one['what'], len(heavy)),
                                        one['kind'], one['where']))


def mysql_schema_diff_read(source) -> dict:
    """A snapshot of the database layout: columns, indexes, links.

    Search: snapshot of a database layout, read columns indexes links into a dict, dump the schema for comparison

    Args:
        source: a command that takes SQL on input and prints the answer as lines
            (like in `mysql_collate_of`): `docker exec -i db mysql -N base`.

    Returns:
        dict: `{kind: {name: (values…)}}` over the kinds from `MYSQL_SCHEMA_DIFF_SQL`.

    Raises:
        RuntimeError: the database did not answer. ⚠ Here we raise rather than return empty:
            an empty snapshot would compare against a full one and declare that production
            holds "nothing" — a thousand-line report, all wrong.
    """
    out = {}

    for kind, sql in MYSQL_SCHEMA_DIFF_SQL.items():
        out[kind] = {one[0]: tuple(one[1:])
                     for one in mysql_source_rows(source, sql.strip(), what=kind)}

    return out


def mysql_schema_diff_format(found, show=40) -> str:
    """The report in words. Empty — the database layouts match.

    Search: schema diff report in words, layouts match message, render the database comparison
    """
    if not found:
        return 'The database layouts match.'

    heavy = sum(1 for one in found if one['what'] in MYSQL_SCHEMA_DIFF_HEAVY)
    out = [f'Divergences: {len(found)}, of them query-breaking: {heavy}.']
    kind_now = ''

    for one in found[:show]:
        if one['kind'] != kind_now:
            kind_now = one['kind']
            out.append(f'\n── {kind_now}')

        out.append(f"  {one['what']:12} {one['where']:44} "
                   f"{one['left']} │ {one['right']}")

    if len(found) > show:
        out.append(f'\n… and {len(found) - show} more')

    return '\n'.join(out)


def main() -> int:
    """CLI: exit code 1 — query-breaking divergences exist; 0 — none.

    Search: schema diff from the command line, compare two databases as cli with exit code, run the schema diff report
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='How the layout of one database differs from another.')
    ap.add_argument('--left', required=True, help='the command of your database')
    ap.add_argument('--right', required=True, help='the command of that database')
    ap.add_argument('--full', action='store_true', help='all divergences')
    ns = ap.parse_args()

    try:
        found = mysql_schema_diff(mysql_schema_diff_read(ns.left),
                                  mysql_schema_diff_read(ns.right))
    except RuntimeError as bad:
        print(f'The comparison failed: {bad}')

        return 2

    print(mysql_schema_diff_format(found, show=10_000 if ns.full else 40))

    return 1 if any(one['what'] in MYSQL_SCHEMA_DIFF_HEAVY for one in found) else 0


def _note(kind, what, where, left, right) -> dict:
    """One finding: the kind, what diverged, the place and both values."""
    return {'kind': kind, 'what': what, 'where': where,
            'left': left or '—', 'right': right or '—'}


if __name__ == '__main__':
    sys.exit(main())
