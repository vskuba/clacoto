"""Apply the project's yoyo migrations at start, creating the database if it is absent.

Search: apply migrations, yoyo migrations up, create database if missing, run migrations at start, migrate schema.
Documentation: mysql_migration
"""
import os

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pymysql (~21 MB RSS) at call time, not at import: every pytest worker collects every
# test file. The test's monkeypatch of `pymysql` is kept: ensure never replaces a cached name.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'pymysql': ('pymysql', None),
})

from urllib.parse import urlparse
from yoyo import read_migrations, get_backend

from clacoto_tools.logging_.logging_ import logger_info
from clacoto_tools.mysql_.mysql_ import mysql_get_url
from clacoto_tools.config_.config_root import config_root_project_root


def mysql_migration_up():
    """Apply the yoyo migrations, and if the database does not exist yet — create it first.

    Search: apply yoyo migrations, create database, migrations at start, migrate up.

    Called at application start. Migrations are taken from `migrations/` in the project
    root and applied under the backend's lock: a parallel process will wait rather than
    apply them a second time.

    ⚠ The database is created by a separate connection **without a chosen database**, and
    an error of this step is survived silently — only a line in the log. Further on yoyo
    will go to connect anyway and fail with its own exception.

    ⚠ The path to migrations is `<project root>/migrations`, the root from `config_root_project_root()`
    (computed from the layer's location, not from cwd). Until 2026-12-14 it was counted as three
    folders up from this file — after the move to `tools/<topic>/` that pointed into the layer's
    `tools/`, and every start logged "No migrations found" without applying anything.
    """
    mysql_url = mysql_get_url()

    parsed = urlparse(mysql_url)
    db_name = parsed.path.lstrip('/')

    logger_info(f'Yoyo: checking whether the database {db_name} exists...')

    _lazy('pymysql')
    try:
        conn = pymysql.connect(
            host=parsed.hostname or 'mysql',
            user=parsed.username or 'developer',
            password=parsed.password or 'password',
            port=parsed.port or 3306
        )
        with conn.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        conn.close()
    except Exception as e:
        logger_info(f"Yoyo: error creating the database: {e}")

    # 2. Now we start the standard yoyo process
    logger_info('Yoyo: mysql migrations start')

    migrations_path = str(config_root_project_root() / 'migrations')

    backend = get_backend(mysql_url)
    migrations = read_migrations(migrations_path)

    if not migrations:
        logger_info("No migrations found")
        return

    # Get the list of migrations that are not applied yet
    to_apply = backend.to_apply(migrations)

    if not to_apply:
        logger_info("No new migrations to apply")
    else:
        logger_info(f"Migrations to be applied: {len(to_apply)}")
        # Print the list of files
        for m in to_apply:
            logger_info(f" - Applying: {os.path.basename(m.path)}")

        with backend.lock():
            backend.apply_migrations(to_apply)
            logger_info("All migrations applied successfully")

    logger_info('Yoyo: mysql migrations finished')
