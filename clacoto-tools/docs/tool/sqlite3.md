# SQLite3 — read a foreign application's database without locking it

> Open a locked SQLite file through a read-only copy, inspect its tables, and scan BLOB columns for a byte pattern.

Search: read a locked sqlite database, sqlite file of a foreign application, scan sqlite blob for text, sqlite localstorage blob, copy sqlite readonly

## 1. What it is for

`sqlite3_` is for databases that belong to another application and may be open, locked, or
written by that application. It makes a read-only copy before reading, extracts key-value data
from a localStorage BLOB, and scans BLOB columns across tables for a raw substring.

The CLI is the main entry point. The module also exposes `sqlite3_connect_readonly`,
`sqlite3_readonly_copy`, `sqlite3_kv_extract`, `sqlite3_localstorage_read`, and `sqlite3_blob_scan`.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db app.db --kv
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db app.db --grep 'token-' --table sessions --column data
```

The CLI needs `--kv` or `--grep`; `--db` alone is an error. `--grep` takes plain text, encoded
as UTF-8 bytes. `--table` narrows the scan to one table; without it the tool looks for tables
whose schema mentions BLOB. `--column` defaults to `value`, and `--column ''` scans every BLOB
column. `--kv` prints the decoded key-value pairs from a localStorage BLOB. The CLI exits 1 on
an error or no match, 0 otherwise.

## 3. Worked example

A running application keeps its SQLite file locked. Copy and inspect it without opening the live
file for writing:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db ~/.local/share/app/state.db --kv
```

The output prints localStorage keys and value prefixes. To find which record contains a marker,
pass the raw text:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.sqlite3_.sqlite3_ --db ~/.local/share/app/state.db --grep 'session-'
```

The scan reports the table, record key, offset, length, and a ten-byte value prefix for each
match. Use `--table` or `--column` to narrow it.

## 4. Known problems

- The tool never writes to the source database. The read-only copy lives under
  `/tmp/.clacoto-sqlite` named by the source path hash and is reused while it exists; delete it
  to re-read a changed database. A scan over a huge BLOB table may take time.
- `--grep` is a raw byte substring, not SQL and not a regular expression. The CLI searches the
  argument as plain UTF-8 text, and its help shows the plain form `xoxc-`; pass it without a `b`
  prefix or quotes.
- `--table` without `--column` scans the `value` column only, not every BLOB column; pass
  `--column ''` to search all of them. A table without the chosen column fails the scan;
  without `--table`, tables whose schema has no BLOB column are skipped.
- A BLOB may be compressed or encrypted by the application. `--kv` only decodes the
  localStorage shape it knows.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0220498f
sqlite3       2f873bca
-->
