"""Database reconnaissance before the query: where the wanted column lies and which tables exist.

Search: database schema reconnaissance, which table has a column, list tables and columns by mask, information_schema query.
Documentation: mysql_sync

`Unknown column 'film' in cyber_order` and "the table cyber_customer does not exist" —
each such miss costs a query and a minute of guessing how the data is named here.
The database schema already lies in `information_schema`, but the query to it is written
afresh every time and usually with a quoting mistake.

Three questions the module closes: which tables (by mask), what columns a table
has, and — the main one — which table at all has a column/word X. All of it on
the standard connection `mysql_get_db_async`, taking as the schema the one in `MYSQL_DATABASE`.

The comparing of two databases is done by `mysql_schema_diff`; here is a look at one.
"""
import argparse
import asyncio
import json
import sys

from clacoto_tools.mysql_.mysql_ import mysql_get_db_async
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser


async def mysql_schema_tables(mask: str = '*') -> list:
    """The tables of the current database: name, rows, comment.

    Search: tables of the current database, table names row counts comments, what tables does this db have

    Args:
        mask: a name filter by mask, as in the shell: `order*`, `*site*`.

    Returns:
        [{'table', 'rows', 'comment'}] — alphabetically.
    """
    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT table_name AS table_name, table_rows AS rows_est,'
            '       table_comment AS comment'
            '  FROM information_schema.tables'
            ' WHERE table_schema = DATABASE() AND table_name LIKE %s'
            ' ORDER BY table_name', (mask.replace('*', '%'),))
        rows = await db.fetchall() or []
    return [{'table': r['table_name'], 'rows': int(r['rows_est'] or 0),
             'comment': r['comment'] or ''} for r in rows]


async def mysql_schema_columns(table: str) -> list:
    """The columns of a table: name, type, nullable, key, description.

    Search: columns of a table with types and keys, column descriptions of a table, what is inside this table

    Raises:
        KeyError: the table is not in the current database — so that the answer "it is
        not here" precedes the query instead of following an error.
    """
    async with mysql_get_db_async() as db:
        await db.execute('SELECT 1 FROM information_schema.tables'
                         ' WHERE table_schema = DATABASE() AND table_name = %s',
                         (table,))
        if not await db.fetchone():
            raise KeyError(f'table {table!r} is not in the current database —'
                           ' look at mysql_schema_tables')
        await db.execute(
            'SELECT column_name AS name, column_type AS type,'
            '       is_nullable AS nullable, column_key AS kv,'
            '       column_comment AS comment'
            '  FROM information_schema.columns'
            ' WHERE table_schema = DATABASE() AND table_name = %s'
            ' ORDER BY ordinal_position', (table,))
        rows = await db.fetchall() or []
    return [{'column': r['name'], 'type': r['type'],
             'nullable': r['nullable'] == 'YES', 'key': r['kv'] or '',
             'comment': r['comment'] or ''} for r in rows]


async def mysql_schema_find(needle: str) -> list:
    """Where a word occurs in the database: columns and tables by substring.

Search: find a word in the database schema, which columns and tables contain a substring, where is this field stored

They search in words: which table holds this field; find a field across the whole schema.

    It answers "which table holds film" and "there is no table with such a name here
    at all" — the empty list is the answer to the second half of the question.

    Returns:
        [{'table', 'column'}] — a column or table name that suited the needle.
    """
    async with mysql_get_db_async() as db:
        await db.execute(
            'SELECT table_name AS table_name, column_name AS column_name'
            '  FROM information_schema.columns'
            ' WHERE table_schema = DATABASE()'
            '   AND (column_name LIKE %s OR table_name LIKE %s)'
            ' ORDER BY table_name, column_name',
            (f'%{needle}%', f'%{needle}%'))
        rows = await db.fetchall() or []
    return [{'table': r['table_name'], 'column': r['column_name']}
            for r in rows]


if __name__ == '__main__':
    ap = ToolArgumentParser(
        description='Schema reconnaissance: tables, columns, where a word lies.')
    sub = ap.add_subparsers(dest='mode', required=True)
    t = sub.add_parser('tables', help='which tables (a name mask is optional)')
    t.add_argument('mask', nargs='?', default='*')
    c = sub.add_parser('columns', help='the columns of a table')
    c.add_argument('table')
    f = sub.add_parser('find', help='where a word occurs')
    f.add_argument('needle')
    ns = ap.parse_args()

    async def _main():
        # The CLI may run off the host: the container name from `.env` is not visible from
        # here, and the pool is started once per process — we start it with a working address
        # before the first query, and further the shared layer will take exactly that one.
        from clacoto_tools.mysql_.mysql_ import mysql_pool_get
        from clacoto_tools.mysql_.mysql_host import mysql_host_address
        await mysql_pool_get(*mysql_host_address())


        if ns.mode == 'tables':
            for one in await mysql_schema_tables(ns.mask):
                print(f'{one["table"]:<40} {one["rows"]:>8}  {one["comment"]}')
            return 0
        if ns.mode == 'columns':
            try:
                for one in await mysql_schema_columns(ns.table):
                    star = ' *' if one['key'] else '  '
                    print(f'{star}{one["column"]:<28} {one["type"]:<16} '
                          f'{"NULL" if one["nullable"] else "NOT NULL":<9} '
                          f'{one["comment"]}')
            except KeyError as err:
                print(err, file=sys.stderr)
                return 1
            return 0
        hits = await mysql_schema_find(ns.needle)
        if not hits:
            print(f'the word {ns.needle!r} is in neither columns nor tables of the current database')
            return 1
        for one in hits:
            print(json.dumps(one, ensure_ascii=False))
        return 0

    async def _cli():
        try:
            return await _main()
        finally:
            # the pool outlives this run: not closing it, connections would reach the
            # garbage collector after the loop ends and shout "Event loop is closed"
            from clacoto_tools.mysql_.mysql_ import mysql_pool_close
            await mysql_pool_close()


    raise SystemExit(asyncio.run(_cli()))
