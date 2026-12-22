# MySQL query — one-off SQL without a password in the command line

> A short read or guarded write against the project database: the address and credentials come from the project, the result is a table or JSON.

Search: one-off mysql query, sql without password in arguments, query the project database from cli, database address outside docker, mask sql values in journal

## 1. What it is for

`mysql_query` runs one statement and closes the connection. It resolves the address through
`mysql_host`, so the host and published port work both inside and outside the container, and
takes credentials from the project environment. `mysql_log` belongs to the same layer: it builds
the journal line for a query without leaking values that look like secrets.

Reading and writing are separate. `sql` accepts read-only statements unless `--write` is given.
Use `tables`, `columns`, `address`, and `await` for reconnaissance and for waiting on a value.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_query tables
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_query columns orders
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_query sql "SELECT id, status FROM orders LIMIT 5" --format json
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_query address
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_query await "SELECT MAX(id) FROM orders" --after 1200 --timeout 300 --interval 10
```

Useful options: `--write`, `--format table|json|csv`, `--limit N`, `--root PATH` for a
neighbouring checkout, `--profile dev|stage` for a remote profile from `.env.local`, and
`--database NAME` to override the configured database.

## 3. Worked example

Check where the connection goes before running a query:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_query address
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_query sql "SELECT COUNT(*) AS n FROM orders" --format json
```

The first call names the resolved host and port. The second returns one JSON row, so the count
can be consumed without parsing an ASCII table. To change a row deliberately, add `--write`:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_query sql "UPDATE orders SET status = 'held' WHERE id = 42" --write
```

## 4. Known problems

- A write without `--write` is refused by design. Add the flag only when the statement is meant
  to change data or schema.
- `--profile` points at a remote environment and often needs a VPN. A connection error names
  that possibility instead of blaming Docker Compose.
- `await` compares the first cell with `--after`; a short timeout reports a timeout, not a
  changed value.
- `--root` reads another checkout's `.env` and finds its container by project directory. It is
  not the same as `--profile`, which never searches for a container.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6d5b054f
mysql_host    40836543  unverified
mysql_log     fe9892dd  unverified
mysql_query   3371a0bd  unverified
-->
