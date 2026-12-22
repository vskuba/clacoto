# MySQL migration — check, preview, seed, and apply yoyo files

> Read a migrations directory the way yoyo reads it, preview what will reach a given database, generate seed rows, and apply the chain.

Search: check yoyo migrations before deploy, unapplied migrations for this database, generate seed rows for a migration, apply migrations at application start

## 1. What it is for

`mysql_migration_check` validates rollout order, guards, mixed-alphabet mistakes, and rerun
risks without executing SQL. `mysql_migration_pending` subtracts the applied ids of a chosen
database and lists the dangerous statements that would run. `mysql_migration_seed` converts JSON
rows from stdin into an `INSERT IGNORE` for a migration. `mysql_migration_up` applies the
project's yoyo chain at start and creates the database when it is absent.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.migration.mysql_migration_check migrations --db
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.migration.mysql_migration_pending migrations --source "ssh prod 'docker exec -i db mysql -N app'"
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.migration.mysql_migration_pending migrations --source "ssh prod 'docker exec -i db mysql -N app'" --check
printf '["studio", "stage"]\n' | PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.migration.mysql_migration_seed dictionary --column name
```

`mysql_migration_up` has no CLI; call `mysql_migration_up()` from application startup. It reads
the database URL from the project configuration and runs the chain under a lock.

## 3. Worked example

Preview before a deploy. The `--source` command receives SQL on stdin and prints the answer; it
is the operator's command, never built from user input:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.migration.mysql_migration_pending \
  migrations --source "ssh prod 'docker exec -i db mysql -N app'" --check
```

The report names files that will not run because they live in a subdirectory, the unapplied
files at the root, and dangerous statements such as `DELETE` or `UPDATE` without `WHERE`.
Without `--source` it can only say what lies in the directory root.

## 4. Known problems

- yoyo does not descend into subdirectories. Files under `migrations/local/` never apply; the
  report lists them separately instead of counting them as pending.
- `mysql_migration_check` is read-only. It does not prove that a guard passes on live data; the
  rehearsal or the preview against the real database does.
- `mysql_migration_pending` names dangerous statements but does not forbid them. Decide with a
  backup in hand.
- A renamed migration id is a new id for yoyo and applies again. With `--db` the check reports
  the new file as `re-runs-on-start` and the old id as `applied-not-on-disk`; two files sharing
  a 14-digit label are reported as `shared-label`. Do not rely on the filename alone.
- `mysql_migration_pending` exits 1 when the going-out set has dangerous spots and 0 when it is
  clean; `--check` only adds the count of directory findings, not their text.
- `mysql_migration_up` needs the application's database URL and runs at startup. It is not a
  substitute for the offline checks.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          1d5a5a70
mysql_migration_check 45e2a02c
mysql_migration_pending 583bbd1b
mysql_migration_seed de90c5de
mysql_migration_up f3c12d06
-->
