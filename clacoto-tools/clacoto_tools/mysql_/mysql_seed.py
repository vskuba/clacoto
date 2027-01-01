"""Filling an empty database: apply the latest seed file if there is no data yet.

Search: seed empty database, initial data sql, fresh install seed, apply seed once, database starting data.
Documentation: mysql_data

The third and final way to deliver SQL to a database, and all three answer
different questions. `mysql_migration_up` moves the **schema** and remembers what is already applied.
`mysql_backup` captures and restores the **entire** state. A seed is
**starting data**: dictionaries, roles and settings without which a fresh install
would not come up at all.

Hence two properties the neighbours do not have:

* **it applies once and only to an empty database.** A seed does not remember what it did
  (it keeps no journal of what was applied), so a second run on a live database
  would double the dictionaries. The "database is empty" check is the only thing standing between
  this and working data;
* **the freshest file by name is taken.** Seed files pile up as exports
  (`seed_2026-08-17_22-20-17.sql`), and the last one is needed — sorting by name
  works while the timestamp sits at the start of the name.

⚠ **Only the project knows what to check emptiness against.** "Database is empty" means "table
X has nothing in it", and which table speaks the truth depends on the schema: for one project it is
the node dictionary, for another — the users. Hence `probe_table` is mandatory and
has no default: a guessed name here would mean that on someone else's schema the check
silently falls into "database is not empty", and the starting data would never arrive.
"""

import os

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pymysql (~21 MB RSS) at call time, not at import: every pytest worker collects every
# test file. The public name stays; a test's monkeypatch of it is kept.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'pymysql': ('pymysql', None),
})

from clacoto_tools.logging_.logging_ import logger_info
from clacoto_tools.mysql_.mysql_ import mysql_conn_get
from clacoto_tools.config_.config_root import config_root_project_root
from clacoto_tools.sql_.sql_split import sql_split_statements

# Where seed files live by default — from the project root.
MYSQL_SEED_DIR = os.path.join('data', 'seeds')

MYSQL_SEED_SUFFIX = '.sql'


def mysql_seed_up(probe_table: str, seeds_dir: str = '') -> dict:
    """
    Apply the latest seed file if the database is empty.

    Search: apply the newest seed to an empty database, seed the dev database from a file, fill an empty db with seed data, seed a throwaway mysql database, fill a fresh temporary mysql database with seed data, seed a disposable mysql database, seed a recreated throwaway mysql database

    Args:
        probe_table: the table emptiness is measured against (see the module
            docstring — it has no default and cannot have one).
        seeds_dir: the directory with `*.sql`. Empty — `data/seeds` from the project root.

    Returns:
        `{'applied': bool, 'file': str, 'statements': int, 'reason': str}` —
        `reason` explains the skip: no files, or the database is not empty.

    Raises:
        Exception: an error applying the SQL. The transaction rolls back entirely —
            a half-applied seed is worse than an unapplied one: part of the dictionaries exists, part
            does not, and a second run no longer passes the emptiness check.
    """
    seed_file = _latest(seeds_dir)
    if not seed_file:
        logger_info(f'Seed: no files found in {_dir(seeds_dir)}, skipping')
        return {'applied': False, 'file': '', 'statements': 0, 'reason': 'no files'}

    if not _fresh(probe_table):
        logger_info('Seed: the database already holds data, skipping')
        return {'applied': False, 'file': seed_file, 'statements': 0,
                'reason': 'database not empty'}

    logger_info(f'Seed: fresh DB, applying {os.path.basename(seed_file)}')

    with open(seed_file, 'r', encoding='utf-8') as f:
        statements = sql_split_statements(f.read())

    conn = mysql_conn_get()
    try:
        with conn.cursor() as cur:
            for statement in statements:
                cur.execute(statement)
        conn.commit()
        logger_info(f'Seed: applied successfully, statements {len(statements)}')
    except Exception as e:
        conn.rollback()
        logger_info(f'Seed: apply error — {e}')
        raise
    finally:
        conn.close()

    return {'applied': True, 'file': seed_file, 'statements': len(statements),
            'reason': ''}


def mysql_seed_split(sql: str) -> list[str]:
    """
    Split an SQL dump into separate statements on `;`.

    Search: split an sql dump into statements, cut a dump on semicolons, statements list from a dump text

    ⚠ The parsing lives in `sql_/sql_split.py` — one implementation for dumps and for migrations. Here
    a door under the old name remains: two projects call it, and renaming
    a public layer function breaks the neighbours silently (`clacoto/CLAUDE.md`).

    ⚠⚠ The parsing used to sit here as its own copy and **deliberately did not parse**
    comments: "exports, not hands, make seed files". For an export that is true,
    and the divergence surfaced not on it: a neighbouring project solved the same task
    with a second copy that understands comments — and of 232 migration files **136**
    parsed differently between the two copies.

    On seed files the move changed nothing: 12 files of two projects, the same
    statement count, the same bodies — the only difference was the dropped header.
    """
    return sql_split_statements(sql)


def _dir(seeds_dir: str) -> str:
    """The seed directory: the one passed in, or `data/seeds` from the project root.

    The copy of the same `_base` in `cronicle_/cronicle_log.py` is deliberate —
    the reason is there too (`rule/code_structure.md`, §3).
    """
    if seeds_dir:
        return os.path.abspath(seeds_dir)

    return os.path.join(str(config_root_project_root()), MYSQL_SEED_DIR)


def _latest(seeds_dir: str) -> str:
    """The freshest seed file by name, or an empty string."""
    directory = _dir(seeds_dir)
    if not os.path.isdir(directory):
        return ''

    files = sorted((f for f in os.listdir(directory) if f.endswith(MYSQL_SEED_SUFFIX)),
                   reverse=True)

    return os.path.join(directory, files[0]) if files else ''


def _fresh(probe_table: str) -> bool:
    """
    Whether the database is empty — by the row count of the probe table.

    ⚠ **A query error means "not empty", not "empty".** The table may not exist
    at all (migrations have not run) or its name may be misspelled — and in both
    cases pouring a seed is forbidden: it would not land on an unready schema, and on a live database with
    a misspelled name it would double the dictionaries. Erring toward inaction here
    is the only right call.
    """
    if not str(probe_table or '').strip():
        raise ValueError('mysql_seed_up: probe_table is required — only the project knows '
                         'what to check the database emptiness against')

    _lazy('pymysql')
    conn = mysql_conn_get()
    try:
        with conn.cursor() as cur:
            # The table name comes from project code, not from a user, but it is
            # taken into back quotes anyway: a name like `order` would otherwise
            # hit a reserved word.
            cur.execute(f'SELECT COUNT(*) FROM `{probe_table}`')
            row = cur.fetchone()
            count = list(row.values())[0] if isinstance(row, dict) else row[0]

        return count == 0
    except pymysql.Error as e:
        logger_info(f'Seed: emptiness check on `{probe_table}` failed — {e}')
        return False
    finally:
        conn.close()
