# Database Migrations — data from a task, timestamps, sandbox, connection blocks

> A task changes data only by a migration file that travels with its branch and applies
> after the merge. yoyo applies migrations by name; a sandbox checks them, never the
> working database. Inside an open connection block no second connection is taken.

Search: change data from a task, migration file name timestamp, yoyo applies migrations, sandbox database for a migration, second connection inside connection block

## 1. Changing data from a task: put the SQL in, do not apply it

A subtask's working directory isolates the **code**, not the database: the `.env` is shared
across all checkouts, the database is one per stand. Hence a rule that is otherwise
non-obvious.

**A subtask that needs to change data lays the SQL down as a migration and does not apply
it.** No `UPDATE` over tables, no `POST /tool/sync`, no editing of workflow steps — nothing
visible outside its branch. The migration travels with the code that requires it, and
applies at start: the person merging the branch sees both halves of the work on one screen.

The reason is not caution but irreversibility. A branch is rolled back with one command,
the database is not. A change made mid-work is immediately seen by neighboring subtasks,
the live pipeline and the roles working at that moment — including the run that is making
the change.

### 1.1 Renaming a tool touches the database

A tool's function name is a key in the registry (`tool` in the DB) and in the workflow
steps that call it by name. You renamed the function — the `tool_name` changed, and
every caller that still sends the replaced key stops working.

An edit of code is thereby reversible, an edit of the database is not, and the database is
common to all the deployments. Therefore: we put SQL as **a migration** and do not apply it
in the course of work — it will arrive together with the branch and apply itself at start.

Such a file is applied **after the branch is merged**, from the same page where they view
the diff: `/admin/task/diff?task=<id>`, the "Migrations" tab. The dry run is there too —
execute in a transaction and roll back, showing how many rows it touches. For a file with
DDL there is no dry run: MySQL commits `ALTER TABLE` implicitly, and a "check" would become
an actual apply.

The log of what was applied — the `migration_manual_log` table: by it you see what was
already run, where, and how it ended.

## 2. Migrations: the name is a timestamp, yoyo applies them

`YYYYMMDDHHMMSS_<what we do>.sql` in `migrations/`. For example
`20260101000000_initial_schema.sql` — the initial schema,
`20260826090000_project_task_metric.sql` — the measurements table.

The stamp is taken with `date +%Y%m%d%H%M%S`, not composed. **Seconds are mandatory:**
rounded to a minute, two works of the same hour take one number, and all of the stamp's
uniqueness is gone — at branch merge that is a conflict, exactly what the timestamp stamp
was introduced to avoid.

Why not `0001`, `0002`. Migrations are written in subtask branches in parallel, and by
numbers they would collide: two branches would create `0002.sql` with different content,
and the merge would silently keep one. A timestamp is unique by itself, and the alphabetical
file order matches the chronological one — that is the order yoyo applies them in.

**The initial schema is frozen.** New tables and `ALTER TABLE` go in a separate file, not
appended to it. Appending means changing an already-applied file: yoyo will not touch it
again (it is in the journal), and on a live database the change will not appear, but on a
new install it will. Two databases will silently drift apart.

**Only yoyo applies**, at application start (`mysql_migration_up`). Running the file by hand
is neither needed nor harmful—rather, harmful: the `_yoyo_migration` journal will not be
updated, and yoyo will apply the file once more.

> ⚠️ **Renaming an applied migration means applying it anew.** yoyo remembers what was
> applied by file name. The hash in the journal is a sha256 **of the name**, not of the
> content, so recording a rename is computed exactly:
> `hashlib.sha256(name.encode()).hexdigest()`.

**There is no database name in the file.** Neither `USE` nor `CREATE DATABASE`: the database
is set by the connection, yoyo creates it itself. Any `USE` in a schema file means a run
"into a sandbox" silently demolishes the working database.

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

The folder is also read by `mysql_migration_check`: it reports an `ALTER` ahead of its
`CREATE`, merged statements, unguarded DDL, a unique key on a defaulted column, missing
stage markers, shared labels and letter swaps.

## 3. Check — in a sandbox, not on the working database

A disposable sandbox database `<working>_sandbox_<stamp>` is raised for the check: the whole
migrations folder applies into it in order, and a new migration and new code are checked
there; afterwards the database is demolished entirely.

There is no data in the sandbox: it checks the schema, not behavior on live data. Copying
working data means carrying personal records and junk into the check. Data needed — the
seed pours it in, the same way it goes into an empty working database.

The grants are narrow: `developer` may create and demolish only databases with the prefix
`project_sandbox_`. Demolishing someone else's database the module refuses itself — the
database name is substituted into the query as text, and a caller's error would otherwise
mean `DROP DATABASE` on the working one.

## 4. Inside a connection block you may not take a second one

The rule: **while `async with mysql_get_db_async() as db` is open, do not call functions
that take a connection themselves.** Either read with the same cursor, or move the call
outside the block.

The violation looks harmless — one extra trip to the database — but under load it gives a
**deadlock, not a slowdown**. The pool is finite (10 here). While requests come one by one,
the handler manages to take the second connection and return both. Let ten come at once —
each holds one and waits for the second one the pool does not have. Everyone waits for each
other forever.

⚠ **The feature is quiet.** No errors occur at all: an exhausted pool does not drop a
request, it waits. From outside the server even "answers" — where the path does not go to
the database (401 is returned before it). In MySQL those connections are visible as plain
`Sleep`: the database does not hold them, the count of busy ones on the application side
does.

A handle that loops over models inside the block and calls `setting_get` with its own
connection each turn takes a second connection per turn. Polled once per second, prod
stops: panel login, LLM calls and a neighboring project's work stop, nothing in the logs.

How to fix — in place:

| Case | Solution |
|---|---|
| a loop reads row by row per element | one query `WHERE key IN (...)` and parsing in memory |
| a repository method is needed | move the call **outside** the block, collecting the data beforehand |
| nesting is unavoidable | pass the cursor as a parameter, do not open a new one |

Such places can be found in a project by an AST walk: collect functions containing
`mysql_get_db_async`, and look for their calls inside other blocks' `async with`. ⚠ The
search gives false positives on same-named methods (`set.add`, `dict.update`) — verify by
eye.

## 5. Why

A task's database change must reach every stand in order; a timestamped yoyo migration and a sandbox check do that.

## 6. Example

❌ Run `UPDATE ...` on the shared database by hand.
✅ Commit `<timestamp>_task_fix.py`, check it in a sandbox, and let yoyo apply it.
