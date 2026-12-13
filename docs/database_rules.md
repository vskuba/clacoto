# Database Rules — schema, migrations, prod safety

> The schema lives in **one** DDL file — it is the single source of truth. Data never
> gets into it. Prod is touched only by hand and only with targeted `ALTER`s.

## 1. The single source of the schema

All `CREATE TABLE` / `ALTER TABLE` / `CREATE INDEX` — **in one migration file**.
A second file with the schema does not exist, and neither do "temporary" migrations next to it.

The reason: once DDL is smeared over ten files, the answer to "what is the schema now"
requires mentally replaying them in the right order. One file is read by eye.

Application order at application start:

```
migrations (DDL)  →  seed (data)
```

### Idempotency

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

### Order of table creation

Tables are created **in FK-dependency order**: first the referenced, then the
referencing. Practically these are levels:

1. independent dictionaries (users, nodes, roles, models)
2. M:N links between them
3. entities referencing the dictionaries
4. child entities (steps, variables, attachments)
5. runtime/journal tables (sessions, traces, requests, logs)

Keep this order both in the migration file and in the repositories' initialization order.

### DDL conventions

- `UNIQUE INDEX` — for an integrity constraint, a plain `INDEX` — for search speed
- a column comment (`COMMENT`) — for everything not obvious from the name
- `ON DELETE CASCADE` — for child records, `ON DELETE SET NULL` — for links to
  a dictionary that may disappear without taking the history with it
- explicit charset/collation at the DB level, not depending on the server default

## 2. Data — never in a migration

A migration describes the **shape**, not the contents. Anything someone may edit in
the UI never appears in the DDL file.

| Data type | Where it lives |
|-----------|-----------|
| Schema | the migration DDL file |
| Architectural data (roles, nodes, agent configurations) | a seed file, generated from the live DB |
| User content | the database only |
| Auto-generated (tools registry, sessions, traces) | not exported at all |

More on seed and backups — `backup_rules.md`.

## 3. Adding a table: checklist

1. `DROP TABLE IF EXISTS` in the demolition block **at the right place by FK**
2. `CREATE TABLE` after the tables it references
3. Repository/accessor — per `code_rules.md` (prefix = namespace)
4. If the table holds manual data — add it to the seed-table list
5. Reset the local DB and a full run from scratch — the check that the FK order is not broken

## 4. Resetting the local database

The standard procedure: tear down the volume/database → bring up the DB service → the application
applies the migration and the seed itself at start.

Check by hand that after the reset the application starts **without FK errors** — that is
the only reliable test of the table order.

## 5. Prod: what is allowed and what is not

> ⚠️ **Never apply the DDL file wholesale on prod.** The file contains `DROP TABLE` and
> usually picks the database itself (`USE <db>`) — so both a "safe" pipe into another host,
> and an attempt to "run it into a test database" demolish working data.

If the file must be run in a sandbox — first **cut the lines that pick the database**
(`sed '1,2d'` or the like), and only then feed it to a client with the test database
explicitly specified.

Rules for working with the prod database:

1. **Schema changes on prod — only targeted `ALTER` / `RENAME` / `CREATE`**,
   written by hand, and **mirrored back into the DDL file immediately**. Otherwise prod and the file
   drift apart silently.
2. **Do not run ad-hoc scripts with a connection pool** without a guaranteed pool close in
   `finally` — leaked connections eat the limit and take the application down.
3. **Set the client encoding explicitly** on every console connection, otherwise
   non-ASCII data looks like `??????` — and that is cosmetics, easily confused with data
   corruption.
4. **A password never appears in text**: neither in documentation, nor in a commit, nor in
   shell history. It is read from an environment file at call time.
5. **Before any data edit — a backup.** Restoring from a backup is cheaper than
   restoring from memory.

## Rakes

1. **The DDL file picks the database itself** — a launch "somewhere else" actually goes into the working one
2. **A new table inserted out of FK order** — falls only on a clean DB; locally,
   with a filled database, the error is invisible
3. **Data got into a migration** — at the next reset they "resurrect" and conflict with
   what the person already fixed in the UI
4. **`UNIQUE` does not catch duplicates when the column has `NULL`** — SQL counts `NULL` as unequal to
   `NULL`; scoped records need a manual upsert (see `env_config_rules.md`)
5. **The default client encoding** — "corrupted" data that is actually intact

## Changing data from a task: put the SQL in, do not apply it

A subtask's working directory isolates the **code**, not the database: the `.env` is shared
across all checkouts, the database is one per stand. Hence a rule that is otherwise
non-obvious.

**A subtask that needs to change data lays the SQL down as a migration and does not apply
it.** No `UPDATE` over tables, no `POST /tool/sync`, no editing of workflow steps —
nothing visible outside its branch. The migration travels with the code that requires
it, and applies at start: the person merging the branch sees both halves
of the work on one screen.

The reason is not caution but irreversibility. A branch is rolled back with one command,
the database is not. A change made mid-work is immediately seen by neighboring
subtasks, the live pipeline and the roles working at that moment — including the
run that is making the change.

A typical case — renaming a tool's function. In code it is a one-line edit, but in the
database it is `tool_name` in the registry and in the workflow steps that call the
tool by name. Registry synchronization on a live stand breaks everything that called
the old name, and does it at once.

Such a file is applied **after the branch is merged**, from the same page where they view
the diff: `/admin/task/diff?task=<id>`, the "Migrations" tab. The dry run is there too —
execute in a transaction and roll back, showing how many rows it touches. For a file with
DDL there is no dry run: MySQL commits `ALTER TABLE` implicitly, and a "check" would
become an actual apply.

What goes into such a file and how it is arranged — `.claude/docs/migration.md`, the section
"Manual data migration". The log of what was applied — the `migration_manual_log` table:
by it you see what was already run, where, and how it ended.

## Migrations: the name is a timestamp, yoyo applies them

`YYYYMMDDHHMMSS_<what we do>.sql` in `migrations/`. For example
`20260101000000_initial_schema.sql` — the initial schema, `20260826090000_project_task_metric.sql`
— the measurements table.

The stamp is taken with `date +%Y%m%d%H%M%S`, not composed. **Seconds are mandatory:**
rounded to a minute, two works of the same hour take one number, and all of the stamp's
uniqueness is gone — at branch merge that is a conflict, exactly what the timestamp
stamp was introduced to avoid.

Why not `0001`, `0002`. Migrations are written in subtask branches in parallel, and
by numbers they would collide: two branches would create `0002.sql` with different content, and
the merge would silently keep one. A timestamp is unique by itself, and the
alphabetical file order matches the chronological one — that is the order yoyo applies them in.

**The initial schema is frozen.** New tables and `ALTER TABLE` go in a separate
file, not appended to it. Appending means changing an already-applied file:
yoyo will not touch it again (it is in the journal), and on a live database the change will not
appear, but on a new install it will. Two databases will silently drift apart.

**Only yoyo applies**, at application start (`mysql_migration_up`). Running the
file by hand is neither needed nor harmful—rather, harmful: the `_yoyo_migration` journal will not be
updated, and yoyo will apply the file once more.

> ⚠️ **Renaming an applied migration means applying it anew.** yoyo
> remembers what was applied by file name. The hash in the journal is a sha256 **of the name**, not of the
> content, so recording a rename is computed exactly:
> `hashlib.sha256(name.encode()).hexdigest()`.

**There is no database name in the file.** Neither `USE` nor `CREATE DATABASE`: the database is set by the
connection, yoyo creates it itself. Earlier the schema had `USE \`project\``, and any
run "into a sandbox" silently demolished the working database.

**Table order — by dependencies.** Creation runs with foreign-key checking on, so the
target table must stand before the referencing one. The check:

```bash
python3 - <<'EOF'
import re
s = open('migrations/20260101000000_initial_schema.sql').read()
creates = [(m.start(), m.group(1)) for m in re.finditer(r'CREATE TABLE `(\w+)`', s)]
pos = {n: i for i, (_, n) in enumerate(creates, 1)}
for i, (start, name) in enumerate(creates, 1):
    end = s.find('CREATE TABLE', start + 10)
    for ref in re.findall(r'REFERENCES `(\w+)`', s[start:end if end > 0 else len(s)]):
        if ref != name and pos.get(ref, 10**6) > i:
            print(f'{name} references {ref}, which is created later')
EOF
```

## Check — in a sandbox, not on the working database

`migration_sandbox_create()` raises a disposable database `<working>_sandbox_<stamp>`,
applies the whole migrations folder into it in order, and returns the name. There you check a new
migration and new code; afterwards the database is demolished entirely.

There is no data in the sandbox: it checks the schema, not behavior on live data.
Copying working data means carrying personal records and junk into the check.
Data needed — the seed pours it in, the same way it goes into an empty working database.

The grants are narrow: `developer` may create and demolish only databases with the prefix
`project_sandbox_`. Demolishing someone else's database the module refuses itself — the database name is
substituted into the query as text, and a caller's error would otherwise mean `DROP DATABASE` on the working one.

## ⚠⚠ Inside a connection block you may not take a second one

The rule: **while `async with mysql_get_db_async() as db` is open, do not call functions
that take a connection themselves.** Either read with the same cursor, or move the call outside
the block.

The violation looks harmless — one extra trip to the database — but under load it gives a **deadlock, not a
slowdown**. The pool is finite (10 here). While requests come one by one, the handler manages
to take the second connection and return both. Let ten come at once — each holds one and waits
for the second one the pool no longer has. Everyone waits for each other forever.

⚠ **The feature is quiet.** No errors occur at all: an exhausted pool does not drop a request, it
waits. From outside the server even "answers" — where the path does not go to the database (401 is returned before
it). In MySQL those connections are visible as plain `Sleep`: the database does not hold them, the count of
busy ones on the application side does.

Live (2026-09-29, RhapsodyAi): the model status handle spun a loop over models inside the block,
each turn calling `setting_get` with its own connection. The page polled the handle
once per second. Prod stood for half an hour: panel login, LLM calls and a neighboring
project's work stopped, nothing in the logs.

How to fix — in place:

| Case | Solution |
|---|---|
| a loop reads row by row per element | one query `WHERE key IN (...)` and parsing in memory |
| a repository method is needed | move the call **outside** the block, collecting the data beforehand |
| nesting is unavoidable | pass the cursor as a parameter, do not open a new one |

Such places can be found in a project by an AST walk: collect functions containing
`mysql_get_db_async`, and look for their calls inside other blocks' `async with`. ⚠ The search
gives false positives on same-named methods (`set.add`, `dict.update`) — verify
by eye.