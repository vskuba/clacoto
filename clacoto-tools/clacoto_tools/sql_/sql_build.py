"""
SQL text with long values: build it so nothing sticks together.

Search: sql for rows with long text, move rows between databases as sql, insert with base64 for long values
Documentation: mysql_sync

Moving rows between databases with `%s` substitution is impossible: it is not a query
to a live connection, but a **file** someone will run later — a migration, a one-off
script, a template for production. Values have to go right into the text, and there
everything awaits them at once: quotes, backslashes, line breaks, `NULL` against the
empty string, a foreign collation.

## ⚠⚠ Why `FROM_BASE64` and not escaping

Escaping must be done flawlessly **every time**; base64 — not once. It has no quotes,
no line breaks, no national letters, and it survives `mysql -e`, a migration file and
an ssh transfer alike.

The price is measured. A handmade build via `CONCAT_WS('\\x1e', …)` spoiled nine
records at once: MySQL took `\\x1e` for the **text "x1e"**, not a separator, and all
fields stuck into the first one. Restoring had to come from a backup.

## ⚠ One field — one assignment

The temptation to gather values into one string and unpack on the spot is great, but a
separator safe in both SQL and data does not exist. That is why `sql_build_update`
makes one assignment per field: more commands, nothing can stick together.

## ⚠ `NULL` is not an empty string

`IFNULL(x, '')` loses the difference between "no value" and "empty value", and it can
matter: a workflow `input` variable's empty string means "nothing was sent", while
`NULL` means "ask for the default". That is why `None` is stored exactly as `NULL`,
not an empty literal.
"""
import argparse
import base64
import json
import re
import sys

# Database object name: letters, digits, underscore. ⚠ Not "just in case": an
# identifier cannot be passed by substitution in SQL, and this is the only defence
# against foreign text in a query to a production schema.
SQL_BUILD_NAME_RE = re.compile(r'[A-Za-z0-9_]+')

# Value length after which we store base64 instead of a literal. Short strings are
# read by eyes, and wrapping them hides the meaning from the human.
SQL_BUILD_INLINE_MAX = 60


def sql_build_value(value, collate: str = '') -> str:
    """
    A value as an SQL piece: literal, `NULL` or `FROM_BASE64(…)`.

    Search: a value as an sql piece, null literal or from base64 chunk, long text safely in an sql statement

    Args:
        value: what to store. `None` gives `NULL`.
        collate: collation name — to append `COLLATE`. ⚠ Only needed where the value
            is **compared** with a column; not needed and harmful for writing.

    Returns:
        An SQL piece, ready to be substituted into the text.

    ⚠ Short strings go as an escaped literal, long ones — base64: a migration file is
    read by eyes, and a one-hundred-sixty-character base64 string instead of the word
    "hello" makes it unreadable for no gain.
    """
    if value is None:
        return 'NULL'

    if isinstance(value, bool):
        return '1' if value else '0'

    if isinstance(value, (int, float)):
        return str(value)

    text = str(value)
    tail = f' COLLATE {collate}' if collate and SQL_BUILD_NAME_RE.fullmatch(collate) \
        else ''

    if len(text) <= SQL_BUILD_INLINE_MAX and not _tricky(text):
        return "'" + text.replace('\\', '\\\\').replace("'", "''") + "'" + tail

    raw = base64.b64encode(text.encode('utf-8')).decode()

    return f"CONVERT(FROM_BASE64('{raw}') USING utf8mb4){tail}"


def sql_build_update(table: str, values: dict, where: dict,
                     collate: str = '') -> list:
    """
    Build an UPDATE: one assignment per field, long text safely.

    Search: build an update with one assignment per field, safe update sql for long text values, update statement for a row with a where

    Args:
        table: the table.
        values: what to write; `None` is stored as `NULL`.
        where: how to identify the row.
        collate: collation for comparisons in `WHERE` — when databases diverge.

    Returns:
        A list of ready commands, one per field.

    Raises:
        ValueError: an unfit table or column name.

    ⚠ **A list, not one command.** Fusing them into `SET a=…, b=…` is possible, and
    the temptation is great, but then one error in a long value spoils the whole row
    at once — exactly how nine agents stuck together. Separately an error costs one
    field.
    """
    _name_check(table)
    if not where:
        raise ValueError('`where` is required: an UPDATE without a condition edits the whole table')

    tail = ' AND '.join(
        f'`{_name_check(key)}` = {sql_build_value(val, collate)}'
        for key, val in where.items())

    return [f'UPDATE `{table}` SET `{_name_check(key)}` = {sql_build_value(val)}'
            f' WHERE {tail};'
            for key, val in values.items()]


def sql_build_insert(table: str, rows: list, ignore: bool = False) -> list:
    """
    An `INSERT` per row to write.

    Search: an insert statement per row, insert ignore sql built from rows, dump rows as insert queries

    Args:
        table: the table.
        rows: a list of dicts "column → value".
        ignore: `INSERT IGNORE` — skip those already there.

    Returns:
        A list of commands.

    ⚠ One command per row, not one with `VALUES (…), (…)`: in the second one an error
    in a single record cancels all, and when moving data that is the worst outcome —
    half the rows left, half did not, and which exactly is unknown.
    """
    _name_check(table)
    word = 'INSERT IGNORE' if ignore else 'INSERT'
    out = []

    for row in rows or []:
        if not row:
            continue
        cols = ', '.join(f'`{_name_check(key)}`' for key in row)
        vals = ', '.join(sql_build_value(val) for val in row.values())
        out.append(f'{word} INTO `{table}` ({cols}) VALUES ({vals});')

    return out


def _name_check(name: str) -> str:
    """    A table or column name — or a refusal.

    ⚠ An identifier is not passed by substitution in any database, so the only
    defence is the check at the entry. Skipping it here means letting foreign SQL
    into a file that is later run on production.
    """
    text = str(name)
    if not SQL_BUILD_NAME_RE.fullmatch(text):
        raise ValueError(f'invalid name: {text!r}')

    return text


def _tricky(text: str) -> bool:
    """    Whether the string holds something that survives escaping poorly."""
    return any(ch in text for ch in ('\n', '\r', '\t', '\\', "'", '"', '\x00'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Build an UPDATE or INSERT with long values safely.')
    parser.add_argument('command', choices=['update', 'insert'])
    parser.add_argument('table')
    parser.add_argument('--values', default='',
                        help='JSON "column: value"; empty — read stdin')
    parser.add_argument('--where', default='',
                        help='JSON "column: value" for the UPDATE')
    parser.add_argument('--collate', default='',
                        help='collation for comparisons in WHERE')
    parser.add_argument('--ignore', action='store_true', help='INSERT IGNORE')
    args = parser.parse_args()

    try:
        payload = json.loads(args.values or sys.stdin.read() or '{}')

        if args.command == 'update':
            if not args.where:
                raise SystemExit('error: --where is required for update')
            lines = sql_build_update(args.table, payload,
                                     json.loads(args.where), args.collate)
        else:
            rows = payload if isinstance(payload, list) else [payload]
            lines = sql_build_insert(args.table, rows, args.ignore)

        print('\n'.join(lines))
    except (ValueError, json.JSONDecodeError) as err:
        raise SystemExit(f'error: {err}')
