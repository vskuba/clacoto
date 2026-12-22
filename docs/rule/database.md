# Database Rules — schema, data and prod safety

> The schema lives in **one** DDL file — it is the single source of truth. Data never gets
> into it. Prod is touched only by hand and only with targeted `ALTER`s.

Search: single source of the schema, data never in a migration, adding a table checklist, reset the local database, prod schema changes by hand

Migrations, data changes from a task and connection blocks — [database
migrations](database_migrations.md).

## 1. The single source of the schema

All `CREATE TABLE` / `ALTER TABLE` / `CREATE INDEX` — **in one migration file**. A second
file with the schema does not exist, and neither do "temporary" migrations next to it.

The reason: once DDL is smeared over ten files, the answer to "what is the schema now"
requires mentally replaying them in the right order. One file is read by eye.

Application order at application start:

```
migrations (DDL)  →  seed (data)
```

### 1.1 Idempotency

The file must apply to any database — empty and filled alike:

```sql
SET FOREIGN_KEY_CHECKS = 0;
DROP TABLE IF EXISTS `<table>`;
-- ... all DROPs at the top of the file
SET FOREIGN_KEY_CHECKS = 1;

CREATE TABLE `<table>` ( ... );
```

`DROP`s are collected at the start of the file, `CREATE`s after, so the FK order does not
block demolition.

### 1.2 Order of table creation

Tables are created **in FK-dependency order**: first the referenced, then the referencing.
Practically these are levels:

1. independent dictionaries (users, nodes, roles, models)
2. M:N links between them
3. entities referencing the dictionaries
4. child entities (steps, variables, attachments)
5. runtime/journal tables (sessions, traces, requests, logs)

Keep this order both in the migration file and in the repositories' initialization order.

### 1.3 DDL conventions

- `UNIQUE INDEX` — for an integrity constraint, a plain `INDEX` — for search speed
- a column comment (`COMMENT`) — for everything not obvious from the name
- `ON DELETE CASCADE` — for child records, `ON DELETE SET NULL` — for links to a dictionary
  that may disappear without taking the history with it
- explicit charset/collation at the DB level, not depending on the server default

## 2. Data — never in a migration

A migration describes the **shape**, not the contents. Anything someone may edit in the UI
never appears in the DDL file.

| Data type | Where it lives |
|-----------|-----------|
| Schema | the migration DDL file |
| Architectural data (roles, nodes, agent configurations) | a seed file, generated from the live DB |
| User content | the database only |
| Auto-generated (tools registry, sessions, traces) | not exported at all |

More on seed and backups — [backup](backup.md).

## 3. Adding a table: checklist

1. `DROP TABLE IF EXISTS` in the demolition block **at the right place by FK**
2. `CREATE TABLE` after the tables it references
3. Repository/accessor — per [code](code.md) §2.2 (prefix = namespace)
4. If the table holds manual data — add it to the seed-table list
5. Reset the local DB and a full run from scratch — the check that the FK order is not
   broken

## 4. Resetting the local database

The standard procedure: tear down the volume/database → bring up the DB service → the
application applies the migration and the seed itself at start.

Check by hand that after the reset the application starts **without FK errors** — that is
the only reliable test of the table order.

## 5. Prod: what is allowed and what is not

> ⚠️ **Never apply the DDL file wholesale on prod.** The file contains `DROP TABLE`, and
> a dump or an old file picks the database itself (`USE <db>`; our own schema files must not,
> `database_migrations.md` §2) — so both a "safe" pipe into another host,
> and an attempt to "run it into a test database" demolish working data.

If the file must be run in a sandbox — first **cut the lines that pick the database**
(`sed '1,2d'` or the like), and only then feed it to a client with the test database
explicitly specified.

Rules for working with the prod database:

1. **Schema changes on prod — only targeted `ALTER` / `RENAME` / `CREATE`**, written by
   hand, and **mirrored back into the DDL file immediately**. Otherwise prod and the file
   drift apart silently.
2. **Do not run ad-hoc scripts with a connection pool** without a guaranteed pool close in
   `finally` — leaked connections eat the limit and take the application down.
3. **Set the client encoding explicitly** on every console connection, otherwise non-ASCII
   data looks like `??????` — and that is cosmetics, easily confused with data corruption.
4. **A password never appears in text**: neither in documentation, nor in a commit, nor in
   shell history. It is read from an environment file at call time.
5. **Before any data edit — a backup.** Restoring from a backup is cheaper than restoring
   from memory.

## 6. Rakes

1. **The DDL file picks the database itself** — a launch "somewhere else" actually goes
   into the working one
2. **A new table inserted out of FK order** — falls only on a clean DB; locally, with a
   filled database, the error is invisible
3. **Data got into a migration** — at the next reset they "resurrect" and conflict with
   what the person already fixed in the UI
4. **`UNIQUE` does not catch duplicates when the column has `NULL`** — SQL counts `NULL` as
   unequal to `NULL`; scoped records need a manual upsert (see
   [env config](env_config.md))
5. **The default client encoding** — "corrupted" data that is actually intact

## 7. Why

A second source of schema or data in a migration makes prod drift; one DDL file and hand-run targeted `ALTER`s keep it reviewable.

## 8. Example

❌ Adding a column in a task migration and letting it run on prod.
✅ Change the single DDL file, and apply a targeted `ALTER` to prod by hand after review.
