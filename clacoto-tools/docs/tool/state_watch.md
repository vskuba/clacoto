# State watch — process memory and a database column watcher

> Keep a value for the life of one process, or watch one database cell and emit a ready-made probe for a sentinel.

Search: in-process state dict, value that survives calls not restarts, watch a database column, sentinel probe for a row value, long job status column

## 1. What it is for

`state_` is a tiny in-process dictionary: `state_get` and `state_set` survive calls but not a
restart. It is not storage and not a setting. `state_watch` reads one column of one row and prints
a probe line that can be handed to a sentinel watch. The value and the probe come from the same
query, so the watch cannot be fed a stale question.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.state_.state_watch jobs status --where id=42
```

`state_watch` takes `table`, `column`, and one or more `--where column=value` conditions. For
process memory use `state_get` and `state_set` from Python:

```python
from clacoto_tools.state_.state_ import state_get, state_set

state_set('last_seen', 42)
print(state_get('last_seen', 0))
```

## 3. Worked example

Watch a long-running training row:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.state_.state_watch jobs status --where id=42
```

The command prints the probe line. Call `state_watch` from Python when you need both the
`value_of` and the `probe`; `value_of` is `None` when the row is missing. A sentinel can run that
probe on an interval and wake you when the value moves. The probe uses the same query as the
value. Table, column, and `where` keys are validated against `[A-Za-z0-9_]+`; other names raise
`ValueError`.

## 4. Known problems

- `state_` lives in one process. Another process, a worker, or a restart sees nothing. Use a
  persistent setting or a database row when the value must survive.
- `state_watch` is read-only. It does not wait, retry, or write the value.
- A `--where` value is compared as given. Use the type the column expects; a string against an
  integer column may return no row.
- The probe line contains the table and column names from the command line. Do not pass user
  input as an identifier.
- The probe line is shell text, but the SQL argument is passed through `shlex.quote`: values
  with spaces, quotes, `$`, backticks, or backslashes stay one shell argument. Table and column
  identifiers are still validated; do not pass user input as identifiers.
- The Python API refuses an empty `where` with `ValueError`; the CLI requires at least one
  `--where`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          62550c29
state         9d9e86ac
state_watch   3ac652dd
-->
