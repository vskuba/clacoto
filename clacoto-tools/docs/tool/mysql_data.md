# MySQL data — dumps, exports, seeds, and query counters

> Move or inspect data outside a live connection: dump and restore, serialize values, seed an empty database, and count query kinds.

Search: mysql dump restore by connection parameters, python value to sql literal, seed an empty database once, count database queries by fingerprint, sql dump text without client

## 1. What it is for

These four modules cover different data jobs. `mysql_backup` takes a dump and restores one from
connection parameters. `mysql_export` turns Python values and table rows into SQL text. `mysql_seed`
applies the newest seed file to a database that is still empty. `mysql_watch` accumulates query
statistics by fingerprint and drains them in batches.

They are library modules, not command-line tools. Import the functions directly.

## 2. How to call

```python
from clacoto_tools.mysql_.mysql_backup import mysql_backup_dump, mysql_backup_restore
from clacoto_tools.mysql_.mysql_export import mysql_export_value, mysql_export_tables
from clacoto_tools.mysql_.mysql_seed import mysql_seed_up
from clacoto_tools.mysql_.mysql_watch import mysql_watch_on, mysql_watch_note, mysql_watch_drain

mysql_backup_dump('backup.sql', host='db', port=3306, user='app', password='secret', db='app')
mysql_backup_restore('backup.sql', host='db', port=3306, user='app', password='secret', db='app')
literal = mysql_export_value("O'Reilly")
mysql_seed_up(probe_table='dictionary', seeds_dir='migrations/seeds')
```

`mysql_backup` uses `mysqldump` when it is installed and falls back to `mysql_export_tables`; the
restore needs the `mysql` client. `mysql_watch_on` starts counting for a process, `mysql_watch_note`
records one query, and `mysql_watch_drain` returns the accumulated batch.

## 3. Worked example

Take a dump, inspect it, and restore it into a separate database:

```python
from clacoto_tools.mysql_.mysql_backup import mysql_backup_dump, mysql_backup_restore

mysql_backup_dump('/tmp/app.sql', 'db', 3306, 'app', 'secret', 'app')
mysql_backup_restore('/tmp/app.sql', 'db', 3306, 'app', 'secret', 'app_copy')
```

For a seed, point `probe_table` at the table whose emptiness proves the database is fresh.
The newest file in `seeds_dir` by name is used:

```python
from clacoto_tools.mysql_.mysql_seed import mysql_seed_up

mysql_seed_up(probe_table='dictionary', seeds_dir='migrations/seeds')
```

## 4. Known problems

- `mysql_seed_up` has no default for `probe_table`. A guessed table either blocks the seed or
  applies it twice; the project must name the table that speaks for its schema.
- A dump made by `mysql_backup` keeps the password out of `ps` by using `MYSQL_PWD`. If the image
  lacks `mysqldump`, the fallback writes a gzip of SQL text and omits triggers and procedures.
- `mysql_export_tables` returns text and does not connect or compress. The caller owns the
  connection and the output file.
- `mysql_watch` keeps one line per fingerprint in process memory. Call `mysql_watch_drain`
  periodically, or the counters are lost when the process ends.
- Values in `mysql_watch` come from the slowest run, not the last one, and secret-looking values
  are masked by the shared journal rules.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          88b00a79
mysql_backup  9ad8bd73  unverified
mysql_export  099233e0  unverified
mysql_seed    ec08625c  unverified
mysql_watch   3836e52c  unverified
-->
