"""SQL serialization: a value into a literal, and tables into a dump text.

Search: python values into sql literals, tables into a dump text, sql serialization without a client
Documentation: mysql_data

`mysql_export_value` turns a Python value into a SQL literal, `mysql_export_tables`
builds the dump text (DDL and rows, table after table). The driver escapes
(`pymysql.converters.escape_string`), not us: our own escaping will sooner or later
miss some character, and the file tears down the middle.

No connection comes here — the caller creates it itself (see `mysql_backup`)
and compresses the result itself: the function returns text, not a file.
"""

import io
from datetime import datetime, timezone

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pymysql (~21 MB RSS) at call time, not at import: every pytest worker collects every
# test file. `import pymysql` brings converters with it (the package imports them itself).
__getattr__, _lazy = function_lazy_importer(globals(), {
    'pymysql': ('pymysql', None),
})


def mysql_export_value(value) -> str:
    """A value into a SQL literal: NULL, bool into 1/0, bytes and strings through the driver.

    Search: value to a sql literal, null bool bytes as sql text, escape a python value into sql
    """
    if value is None:
        return 'NULL'
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, (int, float)):
        return str(value)
    _lazy('pymysql')
    if isinstance(value, (bytes, bytearray)):
        return "'" + pymysql.converters.escape_string(value.decode('utf-8', errors='replace')) + "'"

    return "'" + pymysql.converters.escape_string(str(value)) + "'"


def mysql_export_tables(connection, tables, database='') -> str:
    """The dump text of a table list: DDL and rows, table after table.

    Search: dump text of chosen tables, ddl plus rows for a list of tables, sql dump of selected tables

    `connection` — a live pymysql connection with a dict cursor (rows as dicts),
    `tables` — a list of names. Returns text: compressing into a file and closing the
    connection are done by the caller. Triggers and procedures will not be in it.
    """
    buffer = io.StringIO()
    buffer.write('-- Backup (pymysql fallback)\n')
    buffer.write(f'-- Generated: {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")} UTC\n')
    if database:
        buffer.write(f'-- Database: {database}\n')
    buffer.write('\n')
    buffer.write('SET NAMES utf8mb4;\n')
    buffer.write('SET FOREIGN_KEY_CHECKS = 0;\n\n')

    for table in tables:
        buffer.write(_mysql_export_table(connection, table))

    buffer.write('SET FOREIGN_KEY_CHECKS = 1;\n')

    return buffer.getvalue()


# Deprecated aliases of the `sql_export` names — the module moved to mysql_export and the
# names followed the file; the old ones keep answering (registry: clacoto/clacoto_alias.py).
sql_export_value = mysql_export_value
sql_export_tables = mysql_export_tables


def _mysql_export_table(connection, table: str) -> str:
    """One table: DROP, CREATE and all rows in a single INSERT. An empty one — the DDL only."""
    with connection.cursor() as cursor:
        cursor.execute(f'SHOW CREATE TABLE `{table}`')
        create = list(cursor.fetchone().values())[1]

    lines = [f'-- TABLE: {table}\n', f'DROP TABLE IF EXISTS `{table}`;\n', create + ';\n\n']

    with connection.cursor() as cursor:
        cursor.execute(f'SELECT * FROM `{table}`')
        rows = cursor.fetchall()

    if not rows:
        return '\n'.join(lines)

    columns = list(rows[0].keys())
    values = ['  (' + ', '.join(mysql_export_value(row[c]) for c in columns) + ')' for row in rows]
    lines.append(f'INSERT INTO `{table}` ({", ".join(f"`{c}`" for c in columns)}) VALUES\n')
    lines.append(',\n'.join(values) + ';\n\n')

    return '\n'.join(lines)
