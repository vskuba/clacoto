"""
Carry rows from one database to another, translating links by a natural key.

Search: carry rows between databases by natural key, copy a table from prod to yours, links translated not ids

The task sounds simple — "copy `companion` from production to yours" — yet by hand it is a
long and dangerous job: databases number rows their own way, so an `INSERT` with someone else's `id` either
bumps into a taken number or (worse) glues the row to **someone else's** record.
Links have to be translated: the source's number → natural key → the recipient's number.

    PYTHONPATH=.clacoto/core python -m mysql_.mysql_carry fact \\
      --source "ssh prod 'docker exec -i db mysql -N base'" \\
      --target "docker exec -i db mysql -N base" \\
      --key document_id --translate companion_id:companion:unique_id

## ⚠⚠ Row numbers are never carried

`id` in databases is auto-increment, its own in each. A `companion` row numbered 42 in
production and locally are two different people. Therefore `id` is always excluded from
the carry, and everything that referenced it is translated via `--translate`.

⚠ Exactly on this, carries made "by dumping one table" break: links
are kept numerically and silently point somewhere wrong. The error does not surface until the day
someone opens a card and sees foreign data.

## ⚠⚠ What did not translate is not carried, but named

A row whose `companion_id` found no pair at the recipient **is not inserted**, but
lands in the report. The temptation to put `NULL` is great and costly: you get a record without
an owner that later nobody will identify. Better no row than an
orphan row.

## ⚠ A repeat doubles nothing

The insert goes `INSERT … SELECT … WHERE NOT EXISTS` by the natural key (`--key`),
and the check lives **inside** the insert, not as a separate query before it. A separate
query is two operations, between which a row can appear.

## ⚠⚠ The key must be UNIQUE PER ROW, not by meaning

`--key` is what identifies a row. Give it a column shared by several rows
(`fact.document_id` — one across all a person's facts), and **only the first** will go:
the rest will be cut off by that very check that saves from repeats. The loss will be quiet —
the report will write "30 will go", and one will land.

Therefore the key is checked: no unique index on it — the tool says so
before building. For tables like `fact` you carry not by one column but by
a selection (`--where`) followed by a count comparison.

## ⚠⚠ By default it only shows the SQL

To write you must say so with a word (`--apply`). The carry goes into **someone else's** database, and
seeing the text before writing is cheaper than untangling consequences after. A backup of the recipient
before writing is mandatory: the `deploy.md` rule, §4.5.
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

from clacoto.mysql_.mysql_source import (mysql_source_ask, mysql_source_json,
                                 mysql_source_rows)
from clacoto.mysql_.mysql_export import mysql_export_value

# Columns that are never carried. ⚠ `id` — see ⚠⚠ in the module docstring.
MYSQL_CARRY_SKIP = ('id',)

# How many rows to ask for at a time. ⚠ The answer arrives as one JSON, and on a big table
# it will fit neither in memory nor in arguments: the `--where` selection here is no decoration.
MYSQL_CARRY_CHUNK = 500


def mysql_carry(table, source, target, key, translate=(), where='',
                chunk=MYSQL_CARRY_CHUNK) -> dict:
    """Carry a table's rows between databases: links are translated by a key, id does not travel.

    Search: carry a table between databases, copy rows translating foreign keys, move data with ids not travelling

    Args:
        table: the table — the same one at the source and the recipient.
        source: the source database command (SQL on input, rows as the answer).
        target: the recipient database command.
        key: the natural key — the column by which a row is recognized in both
            databases (`unique_id`, `document_id`). It also cuts off repeats.
        translate: link translations — `[(column, table, key), …]`: the
            `column`'s value is a row number in the `table`, recognized by the `key`.
        where: the row selection condition at the source, without the word `WHERE`.
        chunk: how many rows per query.

    Returns:
        dict: `{sql, carried, lost, columns}` — the text for the recipient, how many rows
        will go, the list of `{row, why}` uncarryables, and the carried columns.

    Raises:
        RuntimeError: the database did not answer; the table has no `key`; `key` is not unique;
            a translation was named for a column the table does not have.

    ⚠⚠ Writes nothing. Writing is `mysql_carry_apply`: building and applying are
    split deliberately, so the text can be read before writing into someone else's database.
    """
    columns = [one for one in _columns(source, table) if one not in MYSQL_CARRY_SKIP]
    if not columns:
        raise RuntimeError(f'{table}: no columns visible — did the database answer empty?')
    if key not in columns:
        raise RuntimeError(f'{table}: the natural key `{key}` is not among the columns')

    # ⚠⚠ A typo in a translation must fall, not pass. A silent skip
    # is the worst of possible outcomes: links stay the source's numbers and point at the
    # recipient to **someone else's** rows, while the report says "carried".
    unknown = [one[0] for one in translate if one[0] not in columns]
    if unknown:
        raise RuntimeError(f"{table}: a translation was named for columns that do not exist: "
                           f"{', '.join(unknown)}")

    # ⚠ Key uniqueness — see ⚠⚠ in the module docstring: a non-unique key will cut off everything
    # but the first row, and do it silently.
    if not _unique(source, table, key):
        raise RuntimeError(f'{table}: `{key}` has no unique index — only the '
                           f'first row will go. You need a key that identifies the row.')

    maps = {one[0]: _translation(source, target, one[1], one[2])
            for one in translate}
    rows = _rows(source, table, columns, where, chunk)

    lines, lost = [], []
    for row in rows:
        ready, why = _translated(row, maps)
        if why:
            lost.append({'row': {key: row.get(key)}, 'why': why})
            continue

        lines.append(_insert(table, columns, ready, key))

    return {'sql': '\n'.join(lines), 'carried': len(lines), 'lost': lost,
            'columns': columns}


def mysql_carry_apply(plan, target) -> dict:
    """Apply the built carry to the recipient database.

    Search: apply the built carry to the receiving db, write the carried rows, execute the carry plan

    Args:
        plan: what `mysql_carry` returned.
        target: the recipient database command.

    Returns:
        dict: `{applied, said}` — whether it went and what the database said.

    ⚠ The whole insert goes **in one** feed: the rows are independent, and a hundred separate
    `docker exec` runs over ssh — that is minutes instead of a second.
    """
    if not plan.get('sql'):
        return {'applied': False, 'said': 'nothing to carry'}

    got = mysql_source_ask(target, plan['sql'])

    return {'applied': got['ok'], 'said': got['said'] or 'written'}


def mysql_carry_format(plan) -> str:
    """The report in words: how many will go, what will not and why.

    Search: carry report in words, how many rows go and what stays, render the carry plan
    """
    out = [f"Rows to go: {plan['carried']}. "
           f"Columns: {len(plan['columns'])} (without `id`)."]

    if plan['lost']:
        out.append(f"\n⚠⚠ Will not go — the link did not translate: {len(plan['lost'])}")
        for one in plan['lost'][:10]:
            out.append(f"    {one['row']} — {one['why']}")
        if len(plan['lost']) > 10:
            out.append(f"    … and {len(plan['lost']) - 10} more")
        out.append('  This is not a loss: a row without an owner is worse than a missing one.')

    return '\n'.join(out)


def main() -> int:
    """CLI: by default prints the SQL; `--apply` writes.

    Search: carry rows between databases from the command line, carry as cli printing sql or applying, copy a table between dbs from the shell
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Carry rows between databases, translating links by a key.')
    ap.add_argument('table', help='the table')
    ap.add_argument('--source', required=True, help='the source database command')
    ap.add_argument('--target', required=True, help='the recipient database command')
    ap.add_argument('--key', required=True, help='the natural key of a row')
    ap.add_argument('--translate', action='append', default=[],
                    help='a link: column:table:key (may repeat)')
    ap.add_argument('--where', default='', help='the selection condition at the source')
    ap.add_argument('--chunk', type=int, default=MYSQL_CARRY_CHUNK)
    ap.add_argument('--apply', action='store_true', help='write into the recipient')
    ns = ap.parse_args()

    links = []
    for one in ns.translate:
        parts = one.split(':')
        if len(parts) != 3:
            print(f'A link is written column:table:key, not «{one}»')

            return 2
        links.append(tuple(parts))

    try:
        plan = mysql_carry(ns.table, ns.source, ns.target, ns.key,
                           translate=links, where=ns.where, chunk=ns.chunk)
    except RuntimeError as bad:
        print(f'Building the carry failed: {bad}')

        return 2

    print(mysql_carry_format(plan))

    if not ns.apply:
        print('\n── SQL (not written, --apply is needed) ──')
        print(plan['sql'] or '(nothing)')

        return 0

    got = mysql_carry_apply(plan, ns.target)
    print(f"\n{'Written' if got['applied'] else 'NOT written'}: {got['said']}")

    return 0 if got['applied'] else 1


def _columns(source, table: str) -> list:
    """The table's columns at the source, in declaration order."""
    rows = mysql_source_rows(
        source,
        'SELECT COLUMN_NAME FROM information_schema.COLUMNS '
        f"WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = '{table}' "
        'ORDER BY ORDINAL_POSITION', what=f'{table}: columns')

    return [one[0].strip() for one in rows]


def _unique(source, table: str, key: str) -> bool:
    """Whether the column has a unique index — that is, whether it identifies a row.

    ⚠ A composite unique index where `key` is only the first column does not give the
    column uniqueness — hence the check for an index **of a single** column.
    """
    rows = mysql_source_rows(
        source,
        'SELECT COUNT(*) FROM information_schema.STATISTICS s '
        'WHERE s.TABLE_SCHEMA = DATABASE() '
        f"AND s.TABLE_NAME = '{table}' AND s.NON_UNIQUE = 0 "
        f"AND s.COLUMN_NAME = '{key}' "
        'AND 1 = (SELECT COUNT(*) FROM information_schema.STATISTICS t '
        '          WHERE t.TABLE_SCHEMA = s.TABLE_SCHEMA '
        '            AND t.TABLE_NAME = s.TABLE_NAME '
        '            AND t.INDEX_NAME = s.INDEX_NAME)', what=f'{table}: indexes')
    head = rows[0][0].strip() if rows and rows[0] else '0'

    return head.isdigit() and int(head) > 0


def _rows(source, table: str, columns: list, where: str, chunk: int) -> list:
    """Source rows as dictionaries — via JSON, not TSV.

    ⚠⚠ Exactly JSON, not TSV: in TSV `NULL` arrives as the word `NULL` and is indistinguishable from
    the string "NULL", and numbers — from strings. For a carry this is the difference between an empty field and
    a field holding a word inside.

    ⚠ The base64 wrapper and parsing are done by `mysql_source_json` — there it is also explained why
    it is needed and why line breaks are stripped in the SQL. Here there is only the query.
    """
    said = ', '.join(f"'{one}', `{one}`" for one in columns)

    return mysql_source_json(
        source,
        f'SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT({said})), JSON_ARRAY()) '
        f'FROM (SELECT * FROM `{table}`'
        + (f' WHERE {where}' if where else '')
        + f' LIMIT {int(chunk)}) one', what=f'{table}: rows')


def _translation(source, target, table: str, key: str) -> dict:
    """Number translation: the source's number → the recipient's number, via a key.

    ⚠ The pair is built from **two** maps, not from a query joining two databases: the databases live in
    different places (one behind ssh), and joining them in one SQL is impossible.
    """
    here, there = {}, {}

    for said, where, into in ((source, 'source', here), (target, 'recipient', there)):
        for row in mysql_source_rows(said, f'SELECT `id`, `{key}` FROM `{table}`',
                                     what=f'{table}: {where} did not give the keys'):
            if len(row) < 2:
                continue
            into[row[0].strip()] = row[1].strip()

    back = {natural: row_id for row_id, natural in there.items()}

    return {row_id: back[natural] for row_id, natural in here.items()
            if natural in back}


def _translated(row: dict, maps: dict) -> tuple:
    """A row with translated links, or the reason the translation failed."""
    ready = dict(row)

    for column, table in maps.items():
        was = row.get(column)
        if was is None:
            continue

        now = table.get(str(was))
        if now is None:
            return {}, f'{column} = {was}: the recipient has no such record'

        ready[column] = int(now)

    return ready, ''


def _insert(table: str, columns: list, row: dict, key: str) -> str:
    """One insert that starts no repeat: the check inside, not before.

    ⚠⚠ `WHERE NOT EXISTS` with the wrapper `(SELECT * FROM t) x`: MySQL does not allow reading
    the same table it inserts into directly — and without the wrapper the query fails with
    `You can't specify target table`.
    """
    said = ', '.join(f'`{one}`' for one in columns)
    values = ', '.join(mysql_export_value(row.get(one)) for one in columns)
    same = mysql_export_value(row.get(key))

    return (f'INSERT INTO `{table}` ({said})\nSELECT {values}\n'
            f' WHERE NOT EXISTS (SELECT 1 FROM (SELECT * FROM `{table}`) x'
            f' WHERE x.`{key}` = {same});')


if __name__ == '__main__':
    sys.exit(main())
