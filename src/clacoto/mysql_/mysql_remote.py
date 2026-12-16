"""
A one-off query to the **production** database — the credentials stay on that machine.

Search: query the production database remotely, credentials stay on that machine, prod db without dumping secrets

The question "what is in table X on production" had to be rewritten from scratch every time:
`cat probe.sql | ssh host 'cd ~/app && set -a && . ./.env.prod && set +a &&
docker exec -i -e MYSQL_PWD="$MYSQL_PASSWORD" container mysql -t
--default-character-set=utf8mb4 -u"$MYSQL_USER" base'`. This incantation
has five places to get wrong: forget `--default-character-set` and Cyrillic in a JSON
column answers "Invalid JSON path expression"; forget `-t` and the answer comes
drifted with tabs nobody can parse; `.env` without `set -a` does not export
variables; a password substituted in here from the local machine shows up in `ps`
on two machines at once.

Local stand-ins do not help here: `mysql_query` knocks at its own database via
`pymysql` at the address from the local `.env`, and production is not visible from
development at all — only through ssh. `ssh_x` is a road primitive, it knows neither mysql
nor the application's `.env`.

`mysql_remote_sql` takes the round on itself: SQL travels through stdin, credentials
are read **on the machine itself** from its `.env` (the secret does not leave production and does
not show up in arguments), the encoding is on, client noise (`[Warning]`,
`bind [` lines) is thrown out, and the exit code is part of the answer, not
an exception. Schema reconnaissance (`tables`/`columns`/`find`) — the same three questions
as `mysql_schema`, only asked of production: `Unknown column` in a live table
costs exactly the same round as locally.

As in `mysql_query`, reading is separated from editing: without `write=True` only
reading queries go out.
"""
import argparse
import shlex
import sys
from pathlib import Path

# The file is run by path too; without this the neighbouring namespaces are not found.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — it lays out hooks/, scripts/ and src/ on the path

from clacoto.ssh_.ssh_x import ssh_x
from clacoto.sql_.sql_split import sql_split_statements

# The first words of a reading query — the same as `MYSQL_QUERY_READ_ONLY` in
# `mysql_query`; the copy is kept by it (code_rules.md, §4.2): a shared file for the sake
# of a tuple would tie the ssh tool to the pymysql driver, which it does not need.
MYSQL_REMOTE_READ = ('select', 'show', 'describe', 'desc', 'explain', 'with')

# The noise the mysql client and ssh push to stderr when the query itself is fine:
# the session warning, the client's `[Warning]` and `bind [` lines — both the live
# production (MariaDB in a container) prints them, and the operator's hands cut them out every time.
MYSQL_REMOTE_QUIET = ('Warning: Permanently added', '[Warning]', 'bind [')


def mysql_remote_sql(sql: str, target: str, *, container: str = 'mysql',
                     env_file: str = '.env', app_dir: str = '',
                     rows: bool = False, write: bool = False) -> dict:
    """One query to the production stack's database; the credentials are read on that host.

    Search: mysql database query; query the prod mysql database; sql against the prod stack.

    Args:
        sql: the query text; no substitutions — values are written in directly, this is
            the operator's one-off look, not the application's path.
        target: where to go — an ssh alias or `user@host` (as in `ssh_x`).
        container: the database container on that host (`prod_mysql`).
        env_file: the application's environment file on that host, taken from
            `MYSQL_USER`/`MYSQL_PASSWORD`/`MYSQL_DATABASE` (production stands
            keep it as a separate file, for example `.env.prod`).
        app_dir: the application's directory on that host, where `env_file` lies;
            `~/…` is resolved.
        rows: True — bare tab-separated rows (for parsing), False — a table for
            the human.
        write: allow queries that change data (like `--write` of
            `mysql_query`).

    Returns:
        {'code': rc, 'output': stdout without noise, 'error': stderr without noise};
        a database that rejected the query — `code` != 0, not an exception.
    """
    if not write and not _mysql_remote_read_only(sql):
        return {'code': -2, 'output': '',
                'error': 'the query changes data — production is guarded: rerun with '
                         'write=True'}
    return _mysql_remote_exec(sql, target, container=container,
                              env_file=env_file, app_dir=app_dir, rows=rows)


def mysql_remote_tables(target: str, like: str = '', **dest) -> list:
    """Which tables exist on production (the mask is as in `LIKE`).

    Search: which tables exist on production, prod table names like a like mask, list prod tables
    """
    sql = 'SHOW TABLES' + (f" LIKE {_quote_word(like)}" if like else '')
    return [row[0] for row in _mysql_remote_rows(sql, target, **dest)]


def mysql_remote_columns(target: str, table: str, **dest) -> list:
    """What columns the production table has: [{'column', 'type', 'null', 'key'}].

    Search: columns of a production table, prod table column types and keys, what columns does this prod table have

    This is the answer to "Unknown column 'created_at'" — before editing the query, not after
    the second miss.
    """
    sql = f'DESCRIBE `{_ident(table)}`'
    return [{'column': row[0], 'type': row[1],
             'null': row[2] if len(row) > 2 else '',
             'key': row[3] if len(row) > 3 else ''}
            for row in _mysql_remote_rows(sql, target, **dest)]


def mysql_remote_find(target: str, word: str, **dest) -> list:
    """Where the name lies at all: the tables and columns that contain this word.

    Search: where does this name live in prod, find a word across prod tables and columns, which prod columns mention this

    Returns `['table.column', …]`; a bare table name — with a dot at the
    end. Before this, the question "in which of forty tables lies the time" cost
    a DESCRIBE enumeration.
    """
    needle = _ident(word).lower()
    sql = (
        'SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS '
        "WHERE TABLE_SCHEMA = DATABASE() AND LOWER(COLUMN_NAME) "
        f"LIKE '%{needle}%' "
        'UNION ALL '
        'SELECT TABLE_NAME, \'\' FROM information_schema.TABLES '
        "WHERE TABLE_SCHEMA = DATABASE() AND LOWER(TABLE_NAME) "
        f"LIKE '%{needle}%' "
        'ORDER BY 1, 2')
    return [f'{row[0]}.{row[1]}' for row in _mysql_remote_rows(sql, target,
                                                               **dest)]


def _mysql_remote_read_only(sql: str) -> bool:
    """Whether the query reads — by the first word of each statement, as in the original.

    We split with the shared `sql_split_statements` for the same reason as there: naive
    splitting by `;` cuts a string and an honest query gets refused.
    """
    words = [one.split(None, 1)[0].lower()
             for one in sql_split_statements(sql) if one]
    return bool(words) and all(word in MYSQL_REMOTE_READ for word in words)


def _mysql_remote_exec(sql: str, target: str, *, container: str = 'mysql',
                       env_file: str = '.env', app_dir: str = '',
                       rows: bool = False, quiet=MYSQL_REMOTE_QUIET) -> dict:
    """Build the script and carry it to the host — the common move of the query and the reconnaissance."""
    head = []
    if app_dir:
        head.append(_cd(app_dir))
    head += ['set -a', f'. {_dot(env_file)}', 'set +a']
    flags = '-N -B' if rows else '-t'
    tail = (f'printf %s "$CLACOTO_SQL" | docker exec -i -e MYSQL_PWD="$MYSQL_PASSWORD" '
            f'{shlex.quote(container)} mysql --default-character-set=utf8mb4 '
            f'{flags} -u"$MYSQL_USER" "$MYSQL_DATABASE"')
    return ssh_x(target, head + [tail], args={'CLACOTO_SQL': _dollar(sql)},
                 quiet=quiet)


def _mysql_remote_rows(sql: str, target: str, container='mysql',
                       env_file='.env', app_dir='', **ignored) -> list:
    """A reconnaissance query as rows of values; the database refusing — an exception.

    The reconnaissance is called exactly when one set out to read — a silent
    empty answer here is worse than a word: the operator will think the tables are empty.
    """
    answer = _mysql_remote_exec(sql, target, container=container,
                                env_file=env_file, app_dir=app_dir, rows=True)
    if answer['code'] != 0:
        raise RuntimeError(f"production did not answer: {(answer['error'] or answer['output'])[-300:]}")
    return [line.split('\t') for line in answer['output'].splitlines() if line]


def _dollar(text: str) -> str:
    """Safeguard the text from `ssh_x` interpretation: a value starting with `$` will be
taken for a reference to the local environment. The added newline is harmless for both
SQL and Python.
    """
    return '\n' + text if text.startswith('$') else text


def _dot(path: str) -> str:
    """The path for `. file`: POSIX searches a bare name by PATH, not in the directory —
    a relative path needs `./` at the start. ⚠ Relativeness is judged by the
    absence of `/`, not by the first letter: `.env.prod` is a bare name with a dot,
    the first version took it for a ready relative path.
    """
    return shlex.quote(path if '/' in path else './' + path)


def _cd(path: str) -> str:
    """`cd` with `~/` resolution: inside quotes the tilde does not expand."""
    if path.startswith('~/'):
        return f'cd "$HOME/{shlex.quote(path[2:])}"'
    return f'cd {shlex.quote(path)}'


def _ident(name: str) -> str:
    """A name to embed into the query: quotes and newlines out of it."""
    return ''.join(ch for ch in name if ch.isalnum() or ch == '_')


def _quote_word(word: str) -> str:
    """A word as a SQL `LIKE` literal: letters, underscore and `%` masks, everything else out."""
    return "'" + ''.join(ch for ch in word if ch.isalnum() or ch in '_%') + "'"


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='a one-off query to the production database; credentials are read on that host '
                    'from its .env')
    ap.add_argument('sql', help='the query; "-" — read from stdin')
    ap.add_argument('--target', required=True, help='where to go: an ssh alias')
    ap.add_argument('--container', default='mysql', help='the database container')
    ap.add_argument('--env', default='.env', help='the environment file on that host')
    ap.add_argument('--dir', default='', help='the application directory on that host')
    ap.add_argument('--rows', action='store_true',
                    help='bare tab-separated rows instead of a table')
    ap.add_argument('--write', action='store_true',
                    help='allow queries that change data')
    ns = ap.parse_args()
    body = sys.stdin.read() if ns.sql == '-' else ns.sql
    out = mysql_remote_sql(body, ns.target, container=ns.container,
                           env_file=ns.env, app_dir=ns.dir, rows=ns.rows,
                           write=ns.write)
    print(out['output'], end='')
    if out['error']:
        print(f"⚠ {out['error']}", file=sys.stderr)
    raise SystemExit(0 if out['code'] == 0 else 1)
