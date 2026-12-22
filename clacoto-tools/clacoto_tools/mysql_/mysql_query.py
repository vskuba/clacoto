"""
A one-off query to the project database — with a ready address, without a password in the command line.

Search: one-off query to the project database, sql from the command line without a password, query with the address from registries
Documentation: mysql_query

The living habit looks like this: `docker exec <container> mysql -uroot -p<password> -e '…'`.
Everything about it is bad at once — the container name is guessed, the password is visible in `ps` and stays
in the history, the answer arrives as an ASCII-art picture, and an access or syntax error
costs a whole round of the model.

Here the credentials come from `.env` (`config`), the address from `mysql_host`
(outside docker it is not the one inside), and the answer is given either as a table for
a human, or as JSON for parsing.

Writing is separated from reading deliberately: `sql` runs read-only queries only, while
`UPDATE`/`DELETE`/`DROP` demand an explicit `--write`. A model told
to "look into the database" must not be able to accidentally change it, and a human
will add one word.

The module is synchronous and one-off: the connection opens and closes per query.
An application needs not it but the pool — `mysql_.mysql_get_db_async`.

`--root <checkout>` aims the query at a **neighbouring** project: the address, port and
credentials come from its `.env`, the container is found by its directory. This way "peeking into
the neighbour's database" stops being `docker exec <neighbour> mysql -p…` with the password in `ps`.

`--profile <name>` — a **remote** database, not your own: everything comes from the keys
`MYSQL_<NAME>_HOST/PORT/USER/PASSWORD/DATABASE/SSL` (`.env.local`), the container is not
searched. This is how environment databases are set up (`--profile dev`, `--profile stage`), reached
directly — often only through a VPN. `MYSQL_<NAME>_SSL=1` —
TLS without certificate verification (like "Use SSL: Require" in Workbench). If the address
does not answer — the error says "VPN?", not "is compose up".
`MYSQL_<NAME>_WIREGUARD=<config>` — a database behind a VPN without a machine-wide VPN: with
the system `wg0` down, its own tunnel is raised for the duration of the query
(`net_wireguard_tcp`, userspace `wireproxy`, no root); `wg0` is up — we go
through it (the same key twice would tear both of them).
⚠ Writing (`--write`) into a profile edits the shared environment: only on
an explicit request. `--database` overrides the database from the settings (on an environment server
there are all the services' databases at once).

`await` — the same query, but out loud until a change: the panel made a pass, migrations
landed, the cache refreshed — the question "did it arrive" is a `SELECT MAX(…)` in a loop. A `sleep`
with a single read lies twice over: a short sleep reads an old snapshot and declares
"did not arrive", a long one waits in vain. Here it is a poll with an interval and a threshold, and the answer
"value changed" — by a number of rounds, not by a feeling.
"""
import argparse
import json
import sys
import time
from pathlib import Path

# The file is run by path (`python3 clacoto/mysql_/mysql_query.py`). Then the file's
# directory sits first on the path, and in it — `mysql_.py`; when searching, `import mysql_`
# prefers the plain module over the package without `__init__.py`, and the neighbour file is "not a package".
# So we remove our own directory from the paths and put `clacoto` at the front.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import clacoto_tools.path  # noqa: F401

import contextlib

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pymysql (~21 MB RSS) at call time, not at import: every pytest worker collects every
# test file. The test's monkeypatch of `pymysql` is kept: ensure never replaces a cached name.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'pymysql': ('pymysql', None),
})

from clacoto_tools.config_.config_ import config_setting
from clacoto_tools.mysql_.mysql_host import mysql_host_address, mysql_host_reachable
from clacoto_tools.net_.net_wireguard import net_wireguard_tcp, net_wireguard_up
from clacoto_tools.sql_.sql_split import sql_split_statements

# The first word of a read-only query. Everything else changes data or schema and needs `--write`.
MYSQL_QUERY_READ_ONLY = ('select', 'show', 'describe', 'desc', 'explain', 'with')

# The column width cap when printing a table: a long JSON in a cell stretches the layout
# over the whole screen, and it cannot be read there anyway — that is what `--format json` is for.
MYSQL_QUERY_CELL_WIDTH = 80


def mysql_query_run(sql: str, params: tuple = (), limit: int = 0, root: str = '',
                    profile: str = '', database: str = '') -> dict:
    """
    Run one query and return the result.

    Search: run one sql query and return rows, one-off query against the project db, quick select from the code

    They ask in words: throw a select into the application database; the credentials pull themselves from .env.

    Args:
        sql: the query text; substitutions are `%s`, values in `params`.
        params: the substitution values.
        limit: cut the output to N rows; 0 — return everything.
        root: the checkout of the **neighbouring** project whose database we go to; empty — this one.
        profile: a remote database from `MYSQL_<PROFILE>_*`; empty — the project database.
        database: override the database name from the settings.

    Returns:
        `{'columns': [names], 'rows': [{column: value}], 'affected': N}`.
        For a read-only query `affected` equals the row count; for a writing one `rows` is empty.

    Raises:
        RuntimeError: the database is unavailable or rejected the query.
    """
    target = mysql_query_target(root, profile)
    if database:
        target['database'] = database
    return mysql_query_exec(sql, target, params, limit)


def mysql_query_exec(sql: str, target: dict, params: tuple = (), limit: int = 0) -> dict:
    """
    Run a query by an explicit address: host, database and credentials arrive as a ready dict.

    Search: query with an explicit address dict, run sql on host port user passed in, query a named database directly

    It serves tools whose address sits not in a profile but in the project registry: they assembled
    `target` (`host`, `port`, `user`, `password`, `database`, `ssl`, `wireguard`) —
    further on the tunnel, the connection and the cut by `limit` are the same as in `mysql_query_run`.

    Raises:
        RuntimeError: the database does not admit or rejected the query.
    """
    _lazy('pymysql')
    with mysql_query_route(target) as (host, port):
        try:
            connection = pymysql.connect(
                host=host, port=port, user=target['user'], password=target['password'],
                database=target.get('database') or None,
                ssl={'check_hostname': False} if target.get('ssl') else None,
                cursorclass=pymysql.cursors.DictCursor,
                autocommit=True, connect_timeout=10, read_timeout=120,
            )
        except pymysql.Error as err:
            raise RuntimeError(f"Database {target['host']}:{target['port']} did not admit: {err}")

        try:
            with connection.cursor() as cursor:
                affected = cursor.execute(sql, params or None)
                rows = list(cursor.fetchall() or ()) if cursor.description else []
                columns = [item[0] for item in (cursor.description or ())]
        except pymysql.Error as err:
            raise RuntimeError(f"Query rejected: {err}")
        finally:
            connection.close()

    if limit:
        rows = rows[:limit]
    return {'columns': columns, 'rows': [_row_json_safe(row) for row in rows], 'affected': affected}


def mysql_query_target(root: str = '', profile: str = '') -> dict:
    """
    Where the connection goes and with which credentials: `host`, `port`, `user`, `password`,
    `database`, `ssl`, `wireguard` (a tunnel config or empty).

    Search: where the connection goes and how, target host port user password resolved, the resolved db target

    Without `profile` — the project database (`MYSQL_*` and the container search, `mysql_host_address`).
    With `profile` — the `MYSQL_<PROFILE>_*` keys as they are, no containers; without `root`
    they are read from `.env`/`.env.local` of the current directory.

    Raises:
        RuntimeError: the profile is not set.
    """
    if not profile:
        host, port = mysql_host_address(root=root)
        return {'host': host, 'port': port,
                'user': config_setting('MYSQL_USER', 'developer', root),
                'password': config_setting('MYSQL_PASSWORD', '', root),
                'database': config_setting('MYSQL_DATABASE', '', root), 'ssl': False,
                'wireguard': ''}

    # A profile is a specific project's remote database: its keys sit in `.env.local`
    # of the current directory, not in the project Clacoto is attached to.
    root = root or '.'
    prefix = f'MYSQL_{profile.upper()}_'
    host = config_setting(prefix + 'HOST', '', root)
    if not host:
        raise RuntimeError(f'profile {profile} is not set: no {prefix}HOST in .env.local')
    port = int(config_setting(prefix + 'PORT', '3306', root) or 3306)
    return {'host': host, 'port': port,
            'user': config_setting(prefix + 'USER', '', root),
            'password': config_setting(prefix + 'PASSWORD', '', root),
            'database': config_setting(prefix + 'DATABASE', '', root),
            'ssl': config_setting(prefix + 'SSL', '', root).lower() in ('1', 'true', 'yes', 'require'),
            'wireguard': config_setting(prefix + 'WIREGUARD', '', root)}


@contextlib.contextmanager
def mysql_query_route(target: dict):
    """
    The address from which the `target` database is actually reachable — for the duration of the block.

    Search: reachable address of the target database, route to the db for the block, tunnel or host fix for the query

    The tunnel (`target['wireguard']`) is raised only if the system `wg0`
    is down: with it up we go directly — the same key twice would tear both tunnels.
    Without a tunnel the address is checked beforehand, so the error says "VPN?", not
    "connection timed out" ten seconds later.

    Yields:
        A `(host, port)` — the original one or the tunnel's local end.

    Raises:
        RuntimeError: there is no tunnel, and the address does not answer.
    """
    host, port = target['host'], target['port']
    if target.get('wireguard') and not net_wireguard_up():
        with net_wireguard_tcp(target['wireguard'], host, port) as local:
            yield local
        return
    if not mysql_host_reachable(host, port, 4.0):
        raise RuntimeError(f'{host}:{port} does not answer — is the VPN up?')
    yield host, port


def mysql_query_read_only(sql: str) -> bool:
    """
    Whether the query reads — and only reads.

    Search: does this query only read, read only check of sql text, is this select only

    The first word of each statement is checked: comments and empty statements
    are skipped. The point is to keep an edit out of a place where a look was asked for.

    Args:
        sql: the query text, possibly of several statements separated by `;`.

    Returns:
        True if every statement begins with a word from `MYSQL_QUERY_READ_ONLY`.
    """
    # ⚠⚠ We split with the SHARED parser, not `.split(';')`. Naive splitting treats
    # a semicolon inside a string as a separator, and an honest read-only query
    # gets refused as "changes data": `… WHERE output LIKE '%;%'` fell apart
    # into `SELECT …` and a stub `%'` whose first word is not on the allowlist.
    # `sql_split_statements` drops comments on its own.
    statements = sql_split_statements(sql)
    words = [item.split(None, 1)[0].lower() for item in statements if item]
    return bool(words) and all(word in MYSQL_QUERY_READ_ONLY for word in words)


def mysql_query_format(result: dict, style: str = 'table') -> str:
    """
    Show the result: `table` — for a human, `json` — for parsing, `csv` — for transfer.

    Search: print query result as table json or csv, result rendering for a human or parsing, format the db answer

    Args:
        result: what `mysql_query_run` returned.
        style: `table`, `json` or `csv`.

    Returns:
        Text ready for printing.
    """
    rows, columns = result.get('rows') or [], result.get('columns') or []
    if style == 'json':
        return json.dumps(rows, ensure_ascii=False, indent=2, default=str)
    if not columns:
        return f"rows changed: {result.get('affected', 0)}"
    if style == 'csv':
        lines = [','.join(columns)]
        lines += [','.join(_csv_cell(row.get(name)) for name in columns) for row in rows]
        return '\n'.join(lines)

    cells = [[_cell(row.get(name)) for name in columns] for row in rows]
    widths = [max(len(columns[i]), *(len(row[i]) for row in cells)) if cells else len(columns[i])
              for i in range(len(columns))]
    out = ['  '.join(name.ljust(widths[i]) for i, name in enumerate(columns)),
           '  '.join('-' * width for width in widths)]
    out += ['  '.join(value.ljust(widths[i]) for i, value in enumerate(row)) for row in cells]
    out.append(f"(rows: {len(rows)})")
    return '\n'.join(out)


def mysql_query_await(sql: str, after: str = '', timeout: float = 90.0,
                      interval: float = 2.0, root: str = '', profile: str = '',
                      database: str = '') -> dict:
    """
    Wait until a query's answer changes — instead of sleeping and repeating by hand.

    Search: wait until a query answer changes, poll a db value instead of sleeping, wait for the database state to move

    Args:
        sql: a read-only query; judged by the same `mysql_query_read_only` as `sql`.
        after: the expected old value of the first cell as a string (`'2026-10-30 12:29:15'`);
            empty — the first poll's value becomes the baseline.
        timeout: the waiting ceiling, seconds.
        interval: the pause between polls, seconds.
        root, profile, database: where we go — as in `mysql_query_run`.

    Returns:
        `{'ok', 'baseline', 'value', 'rounds'}`; on failure `ok=False` plus `error`,
        the error is a value, not an exception: waiting is a normal situation, not a breakdown.

    ⚠⚠ The first cell of the first row is compared: put await on a scalar
    (`MAX(id)`, `COUNT(*)`, `MAX(snapshot_at)`). A multi-column answer where
    something but the first column changed is invisible here — the second column could
    have moved while the first did not.

    ⚠ A threshold, not a poll "at moment X": the panel's pass is synchronized with nothing,
    and a single read right after a restart shows the old snapshot.
    """
    if not mysql_query_read_only(sql):
        raise RuntimeError('await is only for a read-only query')
    deadline, started = time.monotonic() + timeout, time.monotonic()
    baseline, value, rounds = after, None, 0
    while True:
        rounds += 1
        result = mysql_query_run(sql, root=root, profile=profile, database=database)
        columns, rows = result.get('columns') or [], result.get('rows') or []
        value = str(rows[0][columns[0]]) if rows and columns else None
        if not baseline:
            baseline = value  # the first poll set the baseline
        if value != baseline:
            return {'ok': True, 'baseline': baseline, 'value': value,
                    'rounds': rounds, 'seconds': round(time.monotonic() - started, 1)}
        if time.monotonic() >= deadline:
            return {'ok': False, 'baseline': baseline, 'value': value, 'rounds': rounds,
                    'seconds': round(time.monotonic() - started, 1),
                    'error': f'no change in {timeout:g}s'}
        time.sleep(interval)


# ── implementation details ──

def _row_json_safe(row: dict) -> dict:
    """Dates, `Decimal` and bytes — to a string: otherwise the string serializes and prints nowhere."""
    safe = {}
    for key, value in row.items():
        if isinstance(value, bytes):
            safe[key] = value.decode('utf-8', 'replace')
        elif isinstance(value, (int, float, str, bool, type(None))):
            safe[key] = value
        else:
            safe[key] = str(value)
    return safe


def _cell(value) -> str:
    text = '' if value is None else str(value)
    text = text.replace('\n', ' ').replace('\t', ' ')
    return text if len(text) <= MYSQL_QUERY_CELL_WIDTH else text[:MYSQL_QUERY_CELL_WIDTH - 1] + '…'


def _csv_cell(value) -> str:
    text = '' if value is None else str(value)
    return '"' + text.replace('"', '""') + '"' if {',', '"', '\n'} & set(text) else text


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='A one-off query to the project database.')
    parser.add_argument('command', choices=['sql', 'tables', 'columns', 'address', 'await'],
                        help='sql — run the query; tables — list the tables; '
                             'columns — table columns; address — where the connection goes; '
                             'await — wait for the answer to change')
    parser.add_argument('argument', nargs='?', default='', help='the query text or a table name')
    parser.add_argument('--write', action='store_true',
                        help='allow a query that changes data or schema')
    parser.add_argument('--after', default='',
                        help='the expected old value of the first cell — the baseline for await')
    parser.add_argument('--timeout', type=float, default=90.0, help='the waiting ceiling for await, seconds')
    parser.add_argument('--interval', type=float, default=2.0, help='the pause between await polls, seconds')
    parser.add_argument('--format', default='table', choices=['table', 'json', 'csv'])
    parser.add_argument('--limit', type=int, default=0, help='cut the output to N rows')
    parser.add_argument('--root', default='',
                        help='neighbouring project checkout: address and credentials from its .env')
    parser.add_argument('--profile', default='',
                        help='remote database from MYSQL_<PROFILE>_* (.env.local), e.g. dev, stage')
    parser.add_argument('--database', default='', help='database name instead of the configured one')
    args = parser.parse_args()
    where = {'root': args.root, 'profile': args.profile, 'database': args.database}

    try:
        if args.command == 'address':
            target = mysql_query_target(args.root, args.profile)
            route = ('  via wireguard' if target['wireguard'] and not net_wireguard_up()
                     else '  via wg0' if net_wireguard_up() and args.profile else '')
            print(f"{target['host']}:{target['port']}  database={args.database or target['database']} "
                  f"user={target['user']}{'  tls' if target['ssl'] else ''}{route}")
            raise SystemExit(0)

        if args.command == 'await':
            query = args.argument or sys.stdin.read()
            if not query.strip():
                raise SystemExit('error: empty query')
            verdict = mysql_query_await(query, after=args.after, timeout=args.timeout,
                                        interval=args.interval, **where)
            print(f"{'arrived' if verdict['ok'] else 'did not arrive'}: rounds {verdict['rounds']}, "
                  f"{verdict['seconds']} s, {verdict['baseline']!r} -> {verdict['value']!r}")
            raise SystemExit(0 if verdict['ok'] else 1)

        if args.command == 'tables':
            query = 'SHOW TABLES' + (f" LIKE '{args.argument}'" if args.argument else '')
        elif args.command == 'columns':
            if not args.argument:
                raise SystemExit('error: a table is required — `columns <table>`')
            query = f'DESCRIBE `{args.argument}`'
        else:
            query = args.argument or sys.stdin.read()
            if not query.strip():
                raise SystemExit('error: empty query')
            if not args.write and not mysql_query_read_only(query):
                raise SystemExit('error: the query changes data — repeat with --write')

        print(mysql_query_format(mysql_query_run(query, limit=args.limit, **where), args.format))
    except RuntimeError as err:
        raise SystemExit(f"error: {err}")
