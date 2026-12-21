# A SQL file into statements (`clacoto_tools/sql_/sql_split.py`)

> Find those `;` that are truly separators: outside strings, outside names in back-
> quotes, and outside comments. One function for dumps and for migrations. The same
> parse also answers the second question — "where is the syntax here and where are the data"
> (`sql_split_masked`, §5).

## 1. Why a function at all

It would seem, `sql.split(';')`. That is what people write, and it works exactly until the first
file written by hand:

- a semicolon lives **inside values** — in workflow prompts there are dozens of them;
- inside **names** in backquotes;
- inside the **file's head**, where a human explains why the migration is needed.

Naive splitting tears a statement in half, and the half leaves into the database as a separate
garbage query.

```python
from clacoto_tools.sql_.sql_split import sql_split_statements

for statement in sql_split_statements(open(path).read()):
    cursor.execute(statement)
```

## 2. ⚠⚠ The main thing: comments must be parsed

There were two copies of this function, and they diverged exactly here. The layer's version
did not parse comments **deliberately**, and the argument sounded convincing:

> "seed files are made by an export, not by a hand, and a `--` comment with a semicolon
> does not happen in them. A full SQL parse here would cost more than the task."

For an export this is true. The trouble is that a second project solved the same task — on
migration files, which a hand writes, and with a Russian head. There the argument did not hold, and
the copy was started not out of laziness, but because the first one **did not fit**.

The price was measured: of 232 migration files of a neighboring project, **136** were parsed
by the two copies differently. For the initial schema even the count diverged — 108 statements
against 125.

⚠ Hence a rule that costs more than the function itself: **a weak implementation in the layer
is worse than its absence.** Absence makes you write your own and put it nearby; a weak
one looks ready, silently gives the wrong result, and a second author, seeing a divergence, puts
a copy nearby instead of fixing the common one.

## 3. What counts as a boundary

| Device | Why |
|---|---|
| `'`, `"`, `` ` `` open a piece | inside them `;` is text. A backquote too: a column name with a semicolon is possible |
| `\` inside a string eats a pair | otherwise `\'` would have closed the string in the wrong place, and the rest of the file would parse inside out |
| `--` and `#` to the end of line are thrown away | a comment is not a statement: returning it would mean proposing to execute it |

⚠ This is a parse of **text**, not a parse of SQL: there is no grammar here and there will not be.
A full parser would cost more than the task and at the same time would break on the first
dialect extension.

## 4. ⚠ The old name `mysql_seed_split` is a deprecated door

The former name of `sql_split_statements` lives on only as a deprecated alias
(`mysql_/mysql_seed.py`, a row in the alias registry): renaming a public function of the
layer breaks the neighbors silently (`.clacoto/core/CLAUDE.md`), so the door stays until the
usage journal shows no callers. A code grep today shows **no** caller outside clacoto; new
code calls `sql_split_statements` directly. Inside the door — a call of this very function.

The transition cost the seed files nothing, and this was verified, not assumed: 12
files of two projects, the same number of queries, the same statement body.
The difference is only in the dropped head — before, it was glued to the first statement
and left into the database together with it.

## 5. `sql_split_masked` — where is syntax, where are data

```python
from clacoto_tools.sql_.sql_split import sql_split_masked

for no, line in enumerate(sql_split_masked(text).splitlines(), 1):
    ...  # only names, keywords and numbers remain in the line
```

The second question to the same text: not "where are the statements", but **"what here is syntax"**.
It is needed by whoever searches SQL for *signs*, not statements — a substituted letter in a keyword,
a non-breaking space, a dash instead of a minus. The function gives text where every
character inside quotes and comments is replaced with `X`, while line breaks and length
stay intact: a line's number in the answer matches the line's number in the source.

⚠⚠ **The parse must be one for both questions, and this was measured.** The migrations' acceptance
(`mysql_migration_check`) extinguished literals itself, with its own code, and was rewritten
three times — each time wrong in a new way:

| Its own attempt | How it lied | False finds |
|---|---|---|
| cut off `--` first, then quotes | `--` inside prompt text tore the literal | 64 |
| extinguish quotes first, then `--` | an apostrophe in the head's prose (`healthcheck'а`) opened a literal | 677 |
| a line-by-line automaton | a literal with prompt text stretches over twenty lines | 57 |

All three have one cause: quotes, slashes and comments **must not be parsed in
turn**, they must be parsed together, in one pass. Exactly this is what the
`sql_split_statements` scanner does, which is why the second function lives right here and repeats its
walk, instead of starting a fourth parse. After the move, out of 80+ migrations
both sign checks are silent, while a planted Cyrillic `с` in `SELEСT` and
a non-breaking space in `ALTER` are found.

⚠ The boundaries are the same as in §3, and their meaning here is the reverse: there a piece in quotes
was defended from splitting, here it is extinguished. That is why this is one table of rules, not two.
