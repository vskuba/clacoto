# Reconciling column lists in code (sql_align)

> `INSERT` and `SELECT` of one table in one file must list the columns
> in one voice: this tool reconciles the lists by text, without waiting for the fall
> of a test that reads a tuple by index.

## 1. Why

Adding a column to a snapshot table — three manual edits: the `INSERT` list in the
saver, the `SELECT` list in the reader, and the `VALUES` order. Forget one — and
`row[17]` in a test suddenly reads a neighboring column: the failure looks like data
lying, not like a shift. The count of `%s` against the list length diverges — the query
already falls on the live database.

## 2. What is reconciled

- **equal-length lists** of one table in one file: the sets (a column missing/
  extra) and the order (moved);
- the length of the `INSERT` list against the number of **values** in `VALUES` — literals like
  `1, NULL` are counted, functions with commas inside — are not (to remove a false count).

Lists of different length are a regular sub-task read: `SELECT at, price` from a table
the saver writes five columns into — not a divergence.

## 3. What is not here

- **The database schema.** `mysql_schema` reconciles tables with migrations; this module
  connects nowhere and works even with an empty database.
- **Cross-file pairs**: one file writes, another reads — that is someone else's contract.
- **Subqueries and f-strings** assembling columns by string — the list cannot be parsed,
  that is silence, not a find.

## 4. CLI

```bash
python3 -m clacoto_tools.sql_.sql_align [root] [--table name]     # exit 1 — there are divergences
```

## Pitfalls

1. **SQL lives in glued literals** — `'INSERT INTO t (a, ' 'b) VALUES …'`;
   before parsing the text is stitched (`_joined`), otherwise the list shatters into stubs.
2. **The first `from` is not always the needed one** — between `SELECT` and `from` there must
   not turn out to be foreign `select`/`from`/`join`, such a capture is thrown away;
   greed to the first `from` otherwise catches subqueries as a column list.
3. **The order is not a verdict by itself**: a named cursor survives the mismatch, but reading by
   index does not; the find says "the set is the same, the order differs", the reading side decides.
