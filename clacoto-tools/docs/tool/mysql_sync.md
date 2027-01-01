# Db sync — database comparison, migration rehearsal, SQL building

> An edit travels from the working database to prod through a migration, and five places silently lose meaning: auto-numbers, collations, long text, deploy timing, and a breakage present in both databases.

Search: compare two mysql databases by meaning, migration rehearsal twice, doctrine rollback and reapply, collation mismatch in migration, carry rows and translate links, schema diff between databases

## 1. What it is for

The modules answer separate questions, each grown from a breakage. A row comparison is not a
schema comparison, a rehearsal is not acceptance of the SQL file, and matching databases are not
proof that both are correct.

| Question | Module |
|----------|--------|
| how the working database differs from prod's rows | `mysql_snapshot` |
| what in the database is shaped unlike its neighbours | `mysql_snapshot --shape` |
| will a yoyo migration survive live data and a second run | `mysql_rehearse` |
| will a Doctrine migration survive rollback and re-apply | `mysql_rehearse_doctrine` |
| need a throwaway database for tests, in memory only | `mysql_temp` |
| will a query fall on different collations | `mysql_collate` |
| how to put long text into SQL without gluing | `sql_build` |
| did the commit reach prod | `deploy_wait` |
| how structures differ: columns, types, collations, indexes, links | `mysql_schema_diff` |
| where in this database a column lives or a table is named | `mysql_schema` |
| carry rows into another database, translating links by key | `mysql_carry` |
| which migrations really apply on that database | `mysql_migration_pending` |

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_snapshot orders --key order_no --ref 'metadata:_(\d+)_result' --other '...'
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_snapshot orders --key order_no --shape
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_schema_diff --left 'mysql --local' --right 'mysql --prod'
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_schema columns orders
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_rehearse migration.sql --dump '...' --apply '...' --reset '...'
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_collate orders --other '...'
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_temp up testdb --network tests-net --option=--sql-mode=NO_ENGINE_SUBSTITUTION
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_temp down testdb
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_temp list
PYTHONPATH=clacoto-tools python -m clacoto_tools.sql_.sql_build update orders --values '{"note": "long text"}' --where '{"id": 1}'
```

`mysql_snapshot` takes `--key`, `--where`, `--other`, `--ref`, `--shape`, `--depth`, `--sql`,
`--full`, and `--json`; `--ref` needs a field or `field:regex-with-a-number-group`.
`mysql_schema_diff` takes `--left` and `--right` as database commands, plus `--full` to show
every divergence (the report shows the first 40 otherwise) and exits 1 on a query-breaking one.
`mysql_carry` takes `--source`, `--target`, `--key`, `--translate`, `--where`, and `--apply`.

## 3. The questions and who answers them

### 3.1 Asking someone else's database — one skill and one owner

Your own database is available through `.env` (`mysql_query`). Someone else's is not: prod is
behind ssh, a copy is in another container, a rehearsal database is temporary. The convention is
that a database is described by a command taking SQL on input and printing the answer.

`mysql_source` owns that convention: `..._ask` returns the answer as is, `..._rows` returns rows
as a table and raises on refusal, `..._json` returns JSON. A new question goes through it, not
through a private `subprocess`. The convention was spread over six files and drifted: some
counted an empty answer as refusal, some as normal; the `mysql` password warning was discarded
by some and printed as a database error by others. Refusal does not become an exception in
`..._ask`; callers have different rules. `mysql_migration_pending` on a silent database answers
"no comparison was made", while `mysql_schema_diff` must fail, because an empty snapshot would
declare prod empty.

### 3.2 A snapshot and a schema diff are different questions

`mysql_snapshot` compares rows; `mysql_schema_diff` compares structure. The first says prod's
`site` has two more records; the second says the `admin_mark` column is absent. A schema
divergence can look like a data divergence in every row at once.

### 3.3 Carrying rows: numbers never travel

`id` is auto-increment and belongs to each database. `mysql_carry` excludes it and translates
what referenced it through a natural key: number at the source, key, number at the receiver. A
table dump that keeps links by number silently points at other rows.

The carry key must identify a row, not a meaning. A non-unique key cuts everything except the
first and does it quietly (for example `fact.document_id`, one for all a person's facts). The tool
checks for a unique index and refuses before building. A row whose link did not translate is not
inserted and lands in the report; giving it `NULL` is forbidden.

### 3.4 What will travel: yoyo does not descend into subfolders

Files in `migrations/local/` are never applied. That is a fuse: one-off data loads cannot reach
prod. `mysql_migration_pending` shows them on a separate "will not travel" line, so their
existence is visible. Reading rows uses `TO_BASE64` instead of raw JSON: batch mode escapes tabs,
newlines, and backslashes, which breaks JSON. The newlines `TO_BASE64` inserts are removed in
SQL with `REPLACE`, not afterwards: removing them later is too late, because batch mode turns
each into a two-character `\n` already inside the base64.

## 4. Auto-numbers: the comparison's main trap

The databases' `id`s are their own. Rows identical in meaning differ by every number, and a
naive comparison shows everything differs. Worse, a number can live inside a value, such as a
Qdrant key or a step id in JSON. After a transfer, that link points into the void; the prompt's
section disappears and the answer still looks normal.

`mysql_snapshot` compares by key (`name`, `workflow_id,position`) and normalizes links to the same
key through `--ref`. Run without `--ref`, inspect how rows differ, and add one expression per
link kind. `--sql` prints the query for the second database; it builds the row with
`JSON_OBJECT` and leaves `id` out of the body.

## 5. A comparison does not catch a breakage identical in both databases

If both databases received the same migration, a comparison is silent while both are corrupt.
A live case had three of seven steps stored as a string instead of an array; the engine failed
on every entry for twelve hours while the comparison reported no difference. The cause was
shared: both received the same migration, and in it `SET @json = (SELECT JSON_EXTRACT(...))`
folded the array into text.

`--shape` inspects the shape inside one database. `conflict` reports one JSON path whose rows
have different value kinds (for example 4 rows `ARRAY`, 3 rows `STRING`). `swallowed` reports a
string that itself parses as an object or an array; it is needed when the field exists only in
the broken rows. The kinds are named with `JSON_TYPE` words (`ARRAY`, `STRING`, `OBJECT`) so a
finding can be checked by query. A missing path does not count as a type mix. The tool names the
place; a person decides whether a mixed shape is normal.

## 6. Rehearsal: the second run is mandatory

Migrations are applied repeatedly more often than it seems: recovery, a second contour, an
accidental restart. A non-idempotent migration fails or doubles its work.

`mysql_rehearse` takes a slice of prod, raises a copy, applies the migration twice, and compares
outputs. A match is a sign, not proof; the tool compares the `AFTER` lines (and their Cyrillic
counterpart; the whole output when there are none), so a divergence there means the second run
did something else, while a file with only before lines can diverge honestly. For Doctrine
(`--flavor doctrine`), the second run is a rollback and re-apply (`migrate prev`, `migrate`), and
a crooked `down()` is visible only on rollback. `mysql_rehearse_doctrine` uses a disposable MySQL
container in a private docker network, the repository's PHP image over a worktree through
`php_worktree_run`, a rehearsal-only `DATABASE_URL`, per-table row counters, and `--sql-check`
between phases. In the yoyo flavor, tables are extended through foreign keys, including `*_type`
dictionaries: without the parent tables the fill falls on `Cannot add or update a child row`,
without the dictionaries on insert.

The rehearsal does not check how the file is cut. It applies with the `mysql` client, while prod
applies with yoyo, and yoyo calls `sqlparse.split()`, which loses a statement boundary on nested
calls with backslashes. A file accepted twice by the client can be cut into two by yoyo and fail
with `1064`. `merged-statements` in `mysql_migration_check` catches this. Run acceptance together
with the rehearsal, not instead of it.

## 7. Collations: the error waiting for a third database

`utf8mb4_0900_ai_ci` on prod against `utf8mb4_general_ci` locally makes a good query fail with
`ERROR 1267: Illegal mix of collations`. Three places break: comparing a column with
`CONCAT(..., @variable)`, a temporary table (which takes the database collation), and a `UNION`
of tables of different age.

Do not fix with `COLLATE` in a migration: the name suits one database, and the migration travels
to all. Compare by number, or keep the variable for building a string only, not for comparing.

## 8. Long text in SQL

A `%s` substitution does not work in a migration file executed later. The value is laid into the
text, where quotes, slashes, newlines, `NULL`, and empty string await it. `sql_build` writes one
assignment per field, using `FROM_BASE64` for long or tricky text and an escaped literal for
short simple strings. A
home-grown `CONCAT_WS('\x1e', ...)` corrupted nine records because MySQL read `\x1e` as the
text `x1e` and glued all fields into the first.

## 9. "Deploy succeeded" is not "code on prod"

Between CI's green check and the restarted process, seconds or minutes pass. During those
minutes a check answers about the old code, and "the edit does not work" is concluded about a
fix that is already there. Time cannot tell: prod and local clocks differ. The commit can.
`deploy_wait_landed` asks the server itself, not CI.

For `deploy_wait_run`, `--workflow` is nearly mandatory: several processes answer a push, and the
latest is usually a short notification that finishes first. A piece of the name must distinguish:
`deploy` finds both "Deploy to Oracle Cloud" and "On Deploy Status".

## 10. A throwaway database for tests

`mysql_temp` replaces the hand copy every project starts for tests: a `docker run`
on a tmpfs, a wait loop, a `docker rm`. `up` starts a labelled container with
`-d --tmpfs /var/lib/mysql`, publishes it on `127.0.0.1` (docker picks a free
port when none is given, and the real port is read back), waits until a real query
— `SELECT 1` over TCP as the given user into the given database, inside the
container — answers, and prints the connection url plus the `down` command that
removes it. A server that stops is told at once, one that never answers after
`--timeout`; a failed start leaves nothing behind and its log tail is in the error. `--network` attaches the container to a docker network (created with the
same label when missing), and `--option` passes arguments to mysqld.

`down` removes only a container carrying the `clacoto.mysql_temp=1` label, and a
network only when it carries the label and no other container uses it; `list`
shows only labelled containers. There is never a `prune`: a container without the
label is someone else's, and `down` leaves it alone.

## 11. Known problems

- Auto-number comparison reports a difference that is not a data change. Read the sequence before
  concluding that rows differ.
- A breakage identical in both databases is invisible to a comparison. Use an independent
  expectation for that class of bug.
- The first rehearsal is not enough. Run the same migration a second time after the fix; the
  second run is the proof.
- A collation change or long text in SQL fails at execution, not at comparison. Rehearse on the
  target collation and use `sql_build` for values.
- A green deploy is not code on prod. Ask the server which commit is running.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4ccbfc8e
mysql_carry   46e492ba
mysql_collate 1a562c62
mysql_rehearse 719da869
mysql_rehearse_doctrine 936affbf
mysql_schema  65a74797
mysql_schema_diff 26182735
mysql_snapshot b2c689fa
mysql_source  ef1d02de
mysql_temp    9a196f8d  unverified
sql_build     ef39adb8
-->
