"""Database row watcher: current column value plus a ready-made watch probe.

Search: has the long job finished yet, watch a database column value, probe line for a sentinel watch, row status of a training job
Documentation: state_watch

While a worker trains a model for hours, the human (and the agent) lives on
"has it arrived yet" questions. That question is one column of one row, yet
each time it begged for the same shell: mysql client in a container, password
from `.env` as an argument, utf8mb4, Cyrillic JSON keys inside a quoted path.
Here it is a python driver (the password never shows up in processes at all)
plus a ready-made probe line: it can be handed to a sentinel watch as is, and
the watch will wake you with a number when the value moves.

The value and the probe always come from the same query: the watch must not be
fed a stale question, and the probe is assembled from the same arguments.
"""
import re
import shlex

from clacoto_tools.mysql_.mysql_query import mysql_query_run

_IDENT = re.compile(r'^[A-Za-z0-9_]+$')


def state_watch(table, where: dict, column) -> dict:
    """Current column value of a row + a ready-made probe line for a sentinel watch.

    Search: current value of a row column, watch a mysql row for a change, ready-made probe for a database watch

    Args:
        table: table name (`photo_model`).
        where: {'column': 'value'} — row conditions (`{'persona': 'vera'}`).
        column: column to watch (`status`).

    Returns:
        {'value_of': the value or None if the row is missing,
         'probe': a `python -m mysql_.mysql_query sql …` line, executable by a
         sentinel watch from the project root as is}.
    """
    if not where:
        raise ValueError('where must contain at least one condition')
    for name in [table, column, *where]:
        if not _IDENT.match(str(name)):
            raise ValueError(f'name is not latin letters/digits/underscore: {name!r}')
    conds = ' AND '.join(f'`{k}` = %s' for k in where)
    sql = f'SELECT `{column}` FROM `{table}` WHERE {conds} LIMIT 1'
    rows = mysql_query_run(sql, tuple(where.values()))['rows']
    shown = sql
    for v in where.values():
        shown = shown.replace('%s', "'" + str(v).replace("'", "''") + "'", 1)
    probe = shlex.join(['python', '-m', 'mysql_.mysql_query', 'sql', shown,
                        '--format', 'json'])
    return {'value_of': rows[0][column] if rows else None, 'probe': probe}


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='current column value of a database row + a ready-made '
                    'watch probe (repeat --where for complex rows).')
    ap.add_argument('table', help='table name')
    ap.add_argument('column', help='column to watch')
    ap.add_argument('--where', action='append', default=[], required=True,
                    metavar='column=value', help='row condition, repeatable')
    ns = ap.parse_args()
    out = state_watch(ns.table, dict(w.split('=', 1) for w in ns.where),
                      ns.column)
    print(out['probe'])
