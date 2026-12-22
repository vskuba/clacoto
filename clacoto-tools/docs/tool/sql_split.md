# A SQL file into statements — split on semicolons outside strings, quoted names, and comments, and mask literals to inspect syntax

> Split a SQL file on semicolons outside strings, quoted names, and comments, and mask literals to inspect the syntax.

Search: split sql file into statements, semicolon outside strings and comments, sql dump to separate queries, mask sql literals for syntax, sql split masked

## 1. Why a function at all

`sql.split(';')` works until the first hand-written file. A semicolon lives inside values (prompts
have many), inside names in backquotes, and inside the file head where a human explains the
migration. Naive splitting tears a statement in half, and the half leaves for the database as a
separate junk query.

```python
from clacoto_tools.sql_.sql_split import sql_split_statements

for statement in sql_split_statements(open(path).read()):
    cursor.execute(statement)
```

## 2. Commands

There is no CLI. Import the two functions:

```python
from clacoto_tools.sql_.sql_split import sql_split_statements, sql_split_masked

statements = sql_split_statements(text)
masked = sql_split_masked(text)
```

`sql_split_statements` returns a list of statements with comments dropped. `sql_split_masked`
returns text of the same length and line count with literals and comments replaced by `X`.

## 3. The main thing: comments must be parsed

A copy that parsed quotes but not comments was wrong for migrations. A `--` comment in the head
with a semicolon stuck to the first statement, and the initial schema diverged in statement
count. For an export, comments are rare; for a hand-written migration, they are normal. One
parser handles both. A weak implementation in the layer is worse than its absence: it looks
ready, silently gives the wrong result, and another author copies it instead of fixing the
common one.

## 4. What counts as a boundary

| Device | Why |
|--------|-----|
| `'`, `"`, and `` ` `` open a piece | inside them `;` is text. A backquote too: a column name with a semicolon is possible |
| `\` inside a string eats a pair | otherwise `\'` would close the string in the wrong place, and the rest of the file would parse inside out |
| `--` and `#` to the end of line are dropped | a comment is not a statement; returning it would propose to execute it |

This is a parse of text, not a full SQL grammar. A full parser would cost more and break on the
first dialect extension.

## 5. The old name `mysql_seed_split` is a deprecated door

`sql_split_statements` was formerly `mysql_seed_split`. The old name lives on as a deprecated
alias in `mysql_/mysql_seed.py`, so an existing caller keeps working. It is a row in the alias
registry; a public rename breaks neighbours silently, so the alias stays. New code calls
`sql_split_statements` directly. The alias delegates to this function. The old copy deliberately
did not parse comments; the shared parser drops the head, and on seed files the statement count
and bodies stayed the same.

## 6. `sql_split_masked` — where is syntax, where are data

```python
from clacoto_tools.sql_.sql_split import sql_split_masked

for no, line in enumerate(sql_split_masked(text).splitlines(), 1):
    ...  # only names, keywords, and numbers remain in the line
```

The second question to the same text is not "where are the statements" but "what here is
syntax". A substituted letter in a keyword, a non-breaking space in `ALTER`, or a dash instead of
a minus is visible only in the masked text. Every character inside quotes and comments is
replaced with `X`, while line breaks and length stay intact.

The same scanner serves both questions. Parsing quotes, slashes, and comments in separate passes
produces false findings; one pass keeps the boundary rules identical. The boundaries are the same
as in section 4, in reverse: there a piece in quotes was defended from splitting, here it is
extinguished. `mysql_migration_check` uses `sql_split_masked` for its sign checks.

## 7. Worked example

Split a migration and check for a suspicious character in one pass:

```python
from clacoto_tools.sql_.sql_split import sql_split_statements, sql_split_masked

text = open('migrations/0001.sql').read()
statements = sql_split_statements(text)
masked = sql_split_masked(text)
```

`statements` is ready to execute one by one. `masked` has the same line numbers as the source,
so a finding points at the original line.

## 8. Pitfalls

- A semicolon inside a prompt literal is not a separator. Do not fall back to `split(';')` for
  hand-written files.
- A comment at the end of a statement is dropped, not attached. The database does not need it.
- The old alias is for compatibility. New code should not use it.
- The mask replaces characters, not lines. A line number in a masked report matches the source.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          1cb66a05
sql_split     a1f90b5f  unverified
-->
