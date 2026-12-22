# SQLite3 — read a foreign application's database without locking it

> Open a locked SQLite file through a read-only copy, inspect its tables, and scan BLOB columns for a byte pattern.

Search: read a locked sqlite database, sqlite file of a foreign application, scan sqlite blob for text, sqlite localstorage blob, copy sqlite readonly

<!-- pattern_lint: allow name — the sqlite3 page is an established short name; the readme index belongs to another card -->

## 1. What it is for

`sqlite3_` is for databases that belong to another application and may be open, locked, or
written by that application. It makes a read-only copy before reading, lists tables and BLOB
columns, extracts key-value JSON from a localStorage BLOB, and scans a BLOB for a raw substring.

The CLI is the main entry point. The module also exposes `sqlite3_connect_readonly`,
`sqlite3_readonly_copy`, `sqlite3_kv_extract`, `sqlite3_localstorage_read`, and `sqlite3_blob_scan`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db app.db
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db app.db --table sessions
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db app.db --grep 'b"token-"' --table sessions --column data
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db app.db --kv
```

`--grep` takes a Python byte literal. `--table` and `--column` narrow the scan; without them the
tool looks for BLOB columns across tables. `--kv` prints the decoded key-value pairs from a
localStorage BLOB.

## 3. Worked example

A running application keeps its SQLite file locked. Copy and inspect it without opening the live
file for writing:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db ~/.local/share/app/state.db
```

The output lists tables and columns, including BLOB columns. To find which record contains a
marker, pass the byte pattern:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db ~/.local/share/app/state.db --grep 'b"session-"'
```

## 4. Known problems

- The tool never writes to the source database. A scan over a huge BLOB table copies the file
  first and may take time.
- `--grep` is a raw byte substring, not SQL and not a regular expression. Prefix a literal with
  `b` as in the examples.
- `--table` without `--column` still scans BLOB columns; a table with no BLOB column produces
  no rows.
- A BLOB may be compressed or encrypted by the application. `--kv` only decodes the
  localStorage shape it knows.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          5fd2d318
sqlite3       2f873bca  unverified
-->
