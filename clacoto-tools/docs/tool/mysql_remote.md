# Mysql remote — a one-off query to the production database

> Send SQL through ssh stdin, read credentials on that machine from its `.env`, and return a table or bare rows without client noise.

Search: one-off query to production database, sql over ssh stdin, remote mysql credentials from env, database reconnaissance on production, mysql remote find table by column

## 1. Why

A one-off look at production used to be a long shell line with several fragile places: the
container name, the password in `ps`, a missing character set, a missing `-t` (the answer
arrives as unreadable tabs), an unexported `.env`, and stderr silenced so the real error
disappeared. Once `created_at` was written instead of `first_at`, and the script went silent
midway because mysql abandons the file at the first error while stderr was silenced.
`mysql_remote` keeps the same road, ssh, but
assembles it once. The SQL travels through stdin and the environment, not through a command
line, so quotes survive and secrets do not appear in the process list.

The local twins do not reach production. `mysql_query` uses the local `.env`, and `compose_x`
uses the local compose stack. This module is the one road to a remote database.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_remote 'SELECT NOW()' \
  --target example-prod --container app_mysql --env .env.prod --dir appdir
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_remote 'SELECT id FROM orders LIMIT 5' \
  --target example-prod --rows
```

`--target` is the ssh alias. `--container`, `--env`, and `--dir` select the database container,
the environment file, and the application directory on that host. `--rows` prints bare
tab-separated rows; without it the answer is a table. `--write` allows a statement that changes
data.

## 3. Structure

Three layers have separate jobs:

| Layer | Who | What it does |
|-------|-----|--------------|
| the road | `ssh_.ssh_x` | the script goes through stdin; quotes are not eaten and values stay out of `ps` |
| credentials | `set -a && . ./.env*` on the machine | the secret never leaves the host and is not substituted locally |
| client | `docker exec -i ... mysql` in the script | encoding is enabled, output is a table or `-N -B`, noise is filtered |

The SQL travels as `CLACOTO_SQL` through `printf`. Reconnaissance uses the same move with
`-N -B` for parsing. `find` answers which table holds a column or word with one
`information_schema` query instead of cycling through `DESCRIBE`.

## 4. Worked example

Check the server clock, then find which table contains a column name:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.mysql_.mysql_remote 'SELECT NOW()' \
  --target example-prod --container app_mysql --env .env.prod --dir appdir
PYTHONPATH=clacoto-tools python -c "from clacoto_tools.mysql_.mysql_remote import mysql_remote_find; print(mysql_remote_find('example-prod', 'first', container='app_mysql', env_file='.env.prod', app_dir='appdir'))"
```

The first call proves the connection and shows the server time. The second uses the same
credentials and container to find a column without guessing table names.

## 5. Pitfalls

- A bare file name for `.` searches `PATH`, not the current directory. The module adds `./` when
  the name has no slash, so `.env.prod` is sourced from the application directory.
- Editing production requires `--write` (or `write=True` in the API). Without it only reading
  statements pass; the answer carries code `-2` and an error word, not an exception.
- `--dir` expands `~/` only at the start. The rest is quoted as written, because `shlex.quote`
  does not expand the tilde.
- Client noise is filtered by the `MYSQL_REMOTE_QUIET` list (the ssh warning, the client
  `[Warning]`, and `bind [` lines). This module has no `--no-quiet` switch: it always passes
  `MYSQL_REMOTE_QUIET` to `ssh_x`, and the road's `--no-quiet` does not reach these client lines.
  If the client prints a new warning, append its marker; do not remove the old markers.
- `find` lowercases both sides with `LOWER()`; `tables` uses `LIKE` with a quoted mask. `_ident`
  and `_quote_word` keep Unicode letters and digits (`isalnum()`), so Cyrillic table names are
  searchable; `_ident` drops `%`, while `_quote_word` keeps `_` and `%`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          49b18dce
mysql_remote  989be7c9  unverified
-->
