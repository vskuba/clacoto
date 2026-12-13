# Db sync — database comparison, migration rehearsal, SQL building

> An edit travels from the working database to prod through a migration, and on this path there are five places where
> meaning is silently lost: each database has its own auto-numbers, collations differ, long text tears when
> glued, "the deploy succeeded" does not mean "the code is on prod", and a breakage that arrived in both databases
> at once is invisible to a comparison entirely. Four modules answer these questions by name; each
> grew from a breakage, not from an idea.

## 1. The questions and who answers them

| Question | By what |
|--------|-----|
| how the working database differs from prod's | `mysql_.mysql_snapshot` |
| what in the database is shaped unlike the neighbors' | `mysql_.mysql_snapshot --shape` |
| will the migration survive live data and a second run | `mysql_.mysql_rehearse` |
| will a Doctrine migration survive a rollback and a re-apply | `mysql_.mysql_rehearse_doctrine` |
| will a query fall on different collations | `mysql_.mysql_collate` |
| how to put long text into SQL and not glue anything | `sql_.sql_build` |
| did the commit reach prod | `deploy_.deploy_wait` |
| how the databases' **structure** differs: columns, types, collations, indexes, links | `mysql_.mysql_schema_diff` |
| where in **this** database a column lives or how a table is named (no guessing) | `mysql_.mysql_schema` |
| carry rows into another database, translating links by key | `mysql_.mysql_carry` |
| which migrations will really apply **on that** database and what they will do | `mysql_.migration.mysql_migration_pending` |

### ⚠⚠ "Asking someone else's database" — one skill and one owner

Your own database is available via `.env` (`mysql_query`), someone else's — not: prod is behind ssh, a copy is in
another container, a rehearsal database is raised temporarily. For these a
convention formed: **a database is described by a command that takes SQL on input and prints the answer**.

The convention's owner is `mysql_.mysql_source`: `…_ask` (the answer as is),
`…_rows` (rows as a table, refusal as an exception), `…_json` (the answer as JSON).

⚠⚠ The skill was spread over **six** files, and they drifted: some counted an empty
answer as refusal, some as normal; the `mysql` password warning some discarded,
others printed as a database error ("Written: mysql: [Warning] …"). A new question to
someone else's database is asked **through it**, not with your own `subprocess`.

⚠ Refusal deliberately does **not** become an exception in `…_ask`: the callers have different
rules. `mysql_migration_pending` on a silent database honestly answers "no comparison was made", while
`mysql_schema_diff` must fall — an empty snapshot would have compared with a full one and declared
"prod has nothing".

### ⚠ A snapshot and a schema diff — different questions

`mysql_snapshot` compares **rows**, `mysql_schema_diff` — **structure**. The first
says "prod's `site` has two records more", the second — "the `admin_mark` column is not there
at all". Confusing them is expensive: a schema divergence a snapshot shows as a data divergence in
all rows at once.

### ⚠⚠ Carrying rows: numbers never travel

`id` is auto-increment, each database's own, so `mysql_carry` always excludes it, and what
referenced it is translated via the natural key: number at the source → key → number
at the receiver. Exactly this is how "one table dumped" transfers break: links
are kept numerically and silently point **somewhere else**, and it surfaces the day someone
opens a card and sees someone else's data.

⚠ The carry key must identify the **row**, not the meaning: a non-unique one (`fact.document_id`
— one for all a person's facts) will cut everything except the first, and do it quietly. The tool
checks for a unique index and refuses before building.

⚠⚠ A row whose link did not translate is **not inserted** and lands in the report. Giving it
`NULL` is forbidden: you get a record without an owner that nobody will identify later.

### ⚠⚠ What will travel: yoyo does not descend into subfolders

Proven by experience: files in `migrations/local/` are applied **never**. This is not
a gap but a fuse — one-off data loads that have no business on prod
physically cannot get there. `mysql_migration_pending` shows them on a separate
line "will not travel": knowing they exist and will not travel matters more than not seeing them at all.

⚠ `TO_BASE64` instead of direct JSON when reading rows. `mysql` in batch mode escapes
tabs, newlines and backslashes inside values — and breaks the JSON itself with them on the
first record with long text. The newlines `TO_BASE64` inserts every 76
characters are removed **in SQL** (`REPLACE`): removing them afterwards is late, batch mode manages to
turn each into a two-char `\n` already inside the base64.

## 2. ⚠⚠ Auto-numbers: the comparison's main trap

The databases' `id`s are their own. Rows identical in meaning differ by every number — and a naive
comparison shows "everything differs". Worse when the number lies **inside** a value:

    %qdrant_fact_search_676_result_str%     ← 676 is the PROD's step
    "transitions_after": [{"step_id": "633"}]

Such a link after a transfer leads into the void, and this is the quietest of breakages: no
variable — the prompt's section simply disappears, the answer looks normal.

`mysql_snapshot` compares **by key** (`name`, `workflow_id,position`) and normalizes links to the same
key — they are described by `--ref`. Measurement on a live task: 23 "diffs"
without it and 2 real ones with it.

⚠ Link kinds are usually several, and they are found only by residue: run without
`--ref`, look at how the rows differ, add one expression per kind.

⚠ The query for the second database is printed by `--sql`: writing it by hand is not needed, guessing
— dangerous. It builds the row via `JSON_OBJECT` by column names (MySQL has no other
way) and **does not put `id` in the body**: the databases' auto-numbers are their own, and should it
get inside — every row would show a diff.

## 3. ⚠⚠ A comparison does not catch a breakage identical in both databases

This is a separate question, and a comparison never answers it. Live case: of
three steps out of seven the list inside the JSON lay as a string instead of an array, the engine fell
on every entry for twelve hours straight — while the comparison was silent, because prod and
working were corrupted identically. The reason is shared: both received the same
migration, and in it `SET @json = (SELECT JSON_EXTRACT(…))` folded the array into text.

**The databases matching does not mean both are correct. It only means they are
identical.**

`--shape` answers — an inspection of the shape inside one database, without a second one. Two signs:

    type-mix   one JSON path, but the rows' value kinds differ
               (4 rows ARRAY, 3 rows STRING — those three are the broken ones)
    swallowed  a string that itself parses as an object or an array

⚠ The second sign is stronger and needed separately: if the field exists **only**
in the broken rows, there is no majority and nothing to compare with, while "a string containing JSON"
is visible by itself.

⚠ The kinds are named with `JSON_TYPE` words (`ARRAY`, `STRING`, `OBJECT`) deliberately:
the find is checked with a query word for word, without translation.

The noise is measured: over 471 steps of all workflows — **one** find, and a legitimate one
(`workflow_id` is substituted with the `%test_workflow_id%` label in the test workflow).
A missing path does not count as type-mix, otherwise the report would consist of it.

⚠ The tool names the place, the person decides: "sometimes empty, sometimes filled" is
sometimes normal.

## 4. ⚠ Rehearsal: the second run is mandatory

Migrations get applied repeatedly more often than it seems — database recovery, a second contour,
an accidental restart. A non-idempotent one either falls or silently doubles what it did.

`mysql_rehearse` takes a slice of prod, raises a copy, applies **twice** and compares the
outputs. A match is a sign, not a proof (a migration may print the same but do
differently), but a divergence always means trouble.

For PHP services on Doctrine migrations the flavor differs: "the second run" there is not a repeated
apply but **a rollback and a re-apply** (`migrate prev` → `migrate`), and a crooked `down()`
is visible only on rollback. `mysql_rehearse_doctrine` holds this (`--flavor doctrine`):
a disposable mysql container in a private docker network, the repository's PHP image over the worktree
(`project_worktree_php_run`), `DATABASE_URL` — into the rehearsal database only (the live one is
never queried), per-table row counters parsed out of the migration text, and a `--sql-check`
comparison between the phases.

⚠ Tables are derived themselves via foreign keys: without the parents the fill falls on
`Cannot add or update a child row`, without the `*_type` dictionaries — on insert.

⚠⚠⚠ **What the rehearsal does not check: how the file is CUT.** It applies
the migration with the `mysql` client, while prod applies it with yoyo, and they cut differently —
yoyo calls `sqlparse.split()`, and it on nested calls with backslashes
loses the statement boundary. Measured: a file of eight statements the client accepted silently and
twice, while yoyo cut it into **two** and got `1064 … near 'UPDATE …'`; the prod start
fell, the slot rolled back. That is, "the rehearsal passed" does **not** mean "the
migration will apply".

`merged-statements` in `mysql_migration_check` catches this — call the directory's acceptance
(or `deploy_precheck`) **together** with the rehearsal, not instead of it: the rehearsal
answers for data and the second run, the acceptance — for whether the file will arrive.

## 5. ⚠⚠ Collations: the error waiting for a third database

`utf8mb4_0900_ai_ci` on prod against `utf8mb4_general_ci` in the working one — and a query that is good
there falls here:

    ERROR 1267: Illegal mix of collations

Three places this breaks: comparing a column with `CONCAT(…, @variable)`, a temporary
table (takes the **database's** collation, not the source's), a `UNION` of tables of different age.

⚠ **Fixing with `COLLATE` in a migration is forbidden**: the name suits exactly one database, and the
migration travels into all. Good ways — compare by number (numbers have no collation) or keep the
variable for building the string only, not for comparing.

## 6. ⚠ Long text in SQL

A `%s` substitution does not work: a migration is a **file** that will be executed later. The value
is laid into the text, and there quotes, slashes, newlines, `NULL` versus empty string await it.

`sql_build` lays the long value via `FROM_BASE64` — it has neither quotes nor newlines — and does it
**per assignment per field**. The price is measured: a home-grown glue via
`CONCAT_WS('\x1e', …)` corrupted nine records at once, MySQL took `\x1e` for the text
"x1e", and all fields glued into the first.

## 7. ⚠ "Deploy succeeded" ≠ "code on prod"

Between CI's green check and the restarted process seconds pass, sometimes minutes. In
those minutes any check answers about the **old** code, and the conclusion "the edit does not
work" is born — followed by fixing what is already fixed.

You cannot tell by time: prod's timestamps are in its belt, your clock in yours. Only by the
commit. `deploy_wait_landed` asks not CI but the server itself.

⚠ For `deploy_wait_run` the `--workflow` argument is nearly mandatory: several
processes answer a push, and the "latest" is usually a short notification that finishes first. A piece of
the name must **distinguish**: `deploy` finds both "Deploy to Oracle Cloud" and "On Deploy
Status".