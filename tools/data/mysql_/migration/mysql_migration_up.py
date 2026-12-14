import os
import pymysql

from urllib.parse import urlparse
from yoyo import read_migrations, get_backend

from logging_.logging_ import logger_info
from mysql_.mysql_ import mysql_get_url


def mysql_migration_up():
    """Apply the yoyo migrations, and if the database does not exist yet — create it first.

    Called at application start. Migrations are taken from `migrations/` in the project
    root and applied under the backend's lock: a parallel process will wait rather than
    apply them a second time.

    ⚠ The database is created by a separate connection **without a chosen database**, and
    an error of this step is survived silently — only a line in the log. Further on yoyo
    will go to connect anyway and fail with its own exception.

    ⚠ The path to migrations counts from the file — `<root>/migrations`. In a
    standalone checkout of clacoto that is the directory **above** the repository, not inside it.
    """
    mysql_url = mysql_get_url()

    parsed = urlparse(mysql_url)
    db_name = parsed.path.lstrip('/')

    logger_info(f'Yoyo: checking whether the database {db_name} exists...')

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

    current_dir = os.path.dirname(os.path.abspath(__file__))
    migrations_path = os.path.abspath(os.path.join(current_dir, "..", "..", "..", "migrations"))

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
