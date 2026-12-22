"""The domain dictionary → the seed rows of a migration: seeding without duplicates or slips.

Search: dictionary rows into a seed migration, insert ignore from the domain dictionary, seeding without duplicates
Documentation: mysql_migration

A new table with a closed dictionary arrived in a migration with INSERTs that were
laid out by hand: a row generator in a throwaway script, a duplicate word in the
dictionary ("studio" twice) became a duplicate in the database, a glued comma — into
a fix in a blank spot, and a count of strange origin ("44 and 43") nobody compared.
The function does the laying itself and with an honest counter: rows in order,
duplicates collapse into the first occurrence, quotes double up, `None` becomes NULL,
and the row count is visible in the answer — how many there were and how many became.
"""


def mysql_migration_seed(rows, table: str, *, column: str = 'word') -> dict:
    """Lay the seed rows into an `INSERT IGNORE` text for a migration.

    Search: seed rows into insert ignore text, build the seed part of a migration, dictionary to migration inserts

    Args:
        rows: the seed rows: a list of scalars (one `column` column) or
            a list of dicts (the columns are the keys of the first row, and the key order
            is the column order); duplicates collapse into the first occurrence.
        table: the table name.
        column: the column name for scalar rows (not needed with dicts);
            the default is `word`, in Latin script: the column name travels into the
            migration text, and Cyrillic is forbidden in the schema (`rule/code_latin.md`, §1).

    Returns:
        {'sql': the INSERT IGNORE text with VALUES rows in order (empty if
        there are no rows), 'before': int, 'after': int, 'columns': [names]}:
        `before` − `after` — how many duplicates collapsed, and that is the
        check.
    """
    items = list(rows or [])
    cols = (list(items[0]) if items and isinstance(items[0], dict)
            else [column])
    seen, values = set(), []
    for row in items:
        data = row if isinstance(row, dict) else {column: row}
        key = tuple(data.get(c) for c in cols)
        if key in seen:
            continue
        seen.add(key)
        values.append('(' + ', '.join(_lit(data.get(c)) for c in cols) + ')')
    sql = (f'INSERT IGNORE INTO `{table}` ('
           + ', '.join(f'`{c}`' for c in cols) + ') VALUES\n'
           + ',\n'.join(values) + ';') if values else ''
    return {'sql': sql, 'before': len(items), 'after': len(values),
            'columns': cols}


def _lit(value) -> str:
    if value is None:
        return 'NULL'
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace('\\', '\\\\').replace("'", "''") + "'"


if __name__ == '__main__':
    import argparse
    import json
    import sys
    ap = argparse.ArgumentParser(
        description='the seed rows (JSON from stdin) into an INSERT IGNORE for a '
                    'migration; duplicates collapse, the row count is in the answer.')
    ap.add_argument('table', help='the table name')
    ap.add_argument('--column', default='word', help='the column for scalars')
    ns = ap.parse_args()
    print(mysql_migration_seed(json.load(sys.stdin), ns.table, column=ns.column)['sql'])
