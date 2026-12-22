# Reconciling column lists in code (sql_align) — compare INSERT and SELECT columns and check the VALUES count before a read fails

> Compare `INSERT` and `SELECT` column lists of one table inside one file, and check the `VALUES` count, before a tuple read fails.

Search: reconcile insert and select columns, sql column lists in one file, insert values count mismatch, column order drift in code, added a column missed a place

## 1. Why

Adding a column to a snapshot table means three manual edits: the `INSERT` list in the saver, the
`SELECT` list in the reader, and the number of values in `VALUES`. Forget one and a test that
reads a tuple by index starts reading a neighbouring column. The failure looks like data lying,
not like a shift. A `%s` count that diverges from the list length fails only on a live database.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sql_.sql_align [root]
PYTHONPATH=clacoto-tools python -m clacoto_tools.sql_.sql_align src --table orders
```

The command exits 1 when it finds divergences. `--table` limits the check to one table.

## 3. What is reconciled

- **Equal-length lists** of one table in one file: the sets (a missing or extra column) and the
  order (a moved column).
- The length of the `INSERT` list against the number of **values** in `VALUES`. Literals such as
  `1, NULL` are counted; a value containing an opening parenthesis (a function call, or a comma
  inside one) makes the count skip rather than guess.

Lists of different length are a normal sub-task read, for example `SELECT at, price` from a table
whose saver writes five columns. They are not a divergence.

## 4. What is not here

- **The database schema.** `mysql_schema` compares tables with migrations; this module connects
  nowhere and works with an empty database.
- **Cross-file pairs.** One file writes and another reads; that is a foreign contract.
- **Subqueries and f-strings** that assemble columns by string. The list cannot be parsed, and
  silence is the result.

## 5. Worked example

After adding a column to a saver, run the check on the source tree:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sql_.sql_align src
```

The output names the table, the file, and whether the column set or the order differs. Fix the
list in the same file; a different-length `SELECT` is left alone.

## 6. Pitfalls

- SQL lives in glued literals such as `'INSERT INTO t (a, ' 'b) VALUES ...'`. The file text is
  stitched (`_joined`) before parsing, otherwise the list shatters into stubs.
- The first `from` is not always the needed one. Between `SELECT` and `from` there must not be a
  foreign `select`, `from`, or `join`; such a capture is thrown away. A greedy match to the first
  `from` would otherwise catch a subquery as a column list.
- Order is not a verdict by itself. A named cursor survives a mismatch, but reading by index does
  not. The tool reports the order difference; the reading side decides.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0d0ed9e5
sql_align     5399235c
-->
