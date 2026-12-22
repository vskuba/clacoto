"""Taking a dump and restoring the database by connection parameters.

Search: mysqldump and restore by connection parameters, dump a database without a manager client, restore a sql dump to a host
Documentation: mysql_data

The connection arrives as arguments — host/port/user/password/db, without a tie to
a particular deployment: the project pulls them from the config itself and passes them here.

The dump is first taken by the standard utility `mysqldump`; if the image lacks it —
by the fallback path on pymysql itself (through `mysql_export_tables`). Restoring feeds
the dump to the `mysql` client: without the client there is nothing to load with, and
that turns out exactly when the restore is needed.

The password goes to the utility through `MYSQL_PWD`, not as an argument: arguments are
visible in `ps` to anyone who got into the container.
"""

import gzip
import os
import subprocess

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pymysql (~21 MB RSS) at call time, not at import: every pytest worker collects every
# test file. The test's monkeypatch of `pymysql` is kept: ensure never replaces a cached name.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'pymysql': ('pymysql', None),
})

from clacoto_tools.logging_.logging_ import logger_info
from clacoto_tools.mysql_.mysql_export import mysql_export_tables

# Dumping is faster than loading the file back: loading replays the whole file
# line by line and on a live database takes many times longer. Hence the different ceilings.
MYSQL_BACKUP_DUMP_TIMEOUT = 300
MYSQL_BACKUP_RESTORE_TIMEOUT = 600


def mysql_backup_dump(path: str, host: str, port: int, user: str,
                      password: str, db: str) -> None:
    """Takes a dump into a file: first by the standard utility, in its absence — by the driver.

    Search: dump the database to a file, mysqldump with driver fallback, make a sql dump of a db
    """
    try:
        _mysql_backup_dump_mysqldump(path, host, port, user, password, db)
    except FileNotFoundError:
        logger_info('[mysql_backup] mysqldump not found — dumping with the driver, without triggers or procedures')
        _mysql_backup_dump_pymysql(path, host, port, user, password, db)


def mysql_backup_restore(path: str, host: str, port: int, user: str,
                         password: str, db: str) -> None:
    """Unpacks the dump and feeds it to the MySQL client on stdin.

    Search: restore a sql dump into the database, feed the dump to the mysql client, load a dump file into a db

    The client is mandatory: without it a dump can be taken but there is nothing to restore from it.
    """
    with gzip.open(path, 'rb') as archive:
        sql = archive.read()

    env = os.environ.copy()
    env['MYSQL_PWD'] = password

    try:
        result = subprocess.run(
            ['mysql', f'--host={host}', f'--port={port}', f'--user={user}',
             '--default-character-set=utf8mb4', db],
            input=sql, stderr=subprocess.PIPE, env=env, timeout=MYSQL_BACKUP_RESTORE_TIMEOUT)
    except FileNotFoundError:
        raise RuntimeError('the mysql client is not in the image — there is nothing to load the dump with')

    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode('utf-8', errors='replace').strip())


# Deprecated aliases of the `backup_engine` names — the module moved to mysql_backup and the
# names followed the file; the old ones keep answering (registry: clacoto/clacoto_alias.py).
backup_engine_dump = mysql_backup_dump
backup_engine_restore = mysql_backup_restore
BACKUP_ENGINE_DUMP_TIMEOUT = MYSQL_BACKUP_DUMP_TIMEOUT
BACKUP_ENGINE_RESTORE_TIMEOUT = MYSQL_BACKUP_RESTORE_TIMEOUT


def _mysql_backup_dump_mysqldump(path: str, host: str, port: int, user: str,
                                 password: str, db: str) -> None:
    """The standard path. `--single-transaction` — so the snapshot is consistent and
    does not lock the tables: the panel keeps working meanwhile."""
    env = os.environ.copy()
    env['MYSQL_PWD'] = password

    result = subprocess.run(
        ['mysqldump', f'--host={host}', f'--port={port}', f'--user={user}',
         '--single-transaction', '--routines', '--triggers',
         '--default-character-set=utf8mb4', db],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=MYSQL_BACKUP_DUMP_TIMEOUT)

    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode('utf-8', errors='replace').strip())

    with gzip.open(path, 'wb', compresslevel=6) as archive:
        archive.write(result.stdout)


def _mysql_backup_dump_pymysql(path: str, host: str, port: int, user: str,
                               password: str, db: str) -> None:
    """The fallback path: DDL and rows, table after table. It will hold no triggers or
    procedures — in general one cannot rely on their absence."""
    _lazy('pymysql')
    connection = pymysql.connect(
        host=host, port=port, user=user, password=password, db=db,
        cursorclass=pymysql.cursors.DictCursor)
    try:
        with connection.cursor() as cursor:
            cursor.execute('SHOW TABLES')
            tables = [list(row.values())[0] for row in cursor.fetchall()]

        sql = mysql_export_tables(connection, tables, db)

        with gzip.open(path, 'wb', compresslevel=6) as archive:
            archive.write(sql.encode('utf-8'))
    finally:
        connection.close()
