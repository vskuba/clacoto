# Project database — one query with the project's registry and keys

> `project_db` runs one SQL query against a service database in a declared environment. The address,
> database, and credentials come from the project registries; the query is not a shell command and
> never prints a password.

Search: one-off query to the project database, hosts and db from registries, prod read only, sql against the project db with env credentials

## 1. What it is for

Use `project_db` when the database is declared in the project's `EnvRegistry` and `ServiceRegistry`.
It resolves the service, chooses the database for the environment, reads the `<PREFIX>_<ENV>_<FIELD>`
credentials from the main checkout, runs the query, and formats the rows. For an explicit host,
database, and credential dictionary without project registries, use the universal `mysql_` tools.

The order is: declare the environment and service registries, then run the query, then optionally
save the trace.

## 2. Commands

```bash
python -m clacoto.project.project_db '<sql>' --env <env> [--service <service>]
    [--param VALUE ...] [--limit N] [--allow-write]
    [--style table|json|csv] [--save] [--root DIR]
```

- `sql` is one statement; placeholders are `%s`, and each `--param` supplies one value in order.
- `--env` is required and must be in the environment registry.
- `--service` is any name or alias the service registry knows; it selects the database when the
  environment registry has one for that service.
- `--limit N` cuts the printed rows.
- `--allow-write` permits an edit only where the registry does not forbid it. Production is
  read-only by default through `prod_read_only`.
- `--style` is `table`, `json`, or `csv`.
- `--save` writes a trace through `project_run_artifact` (module
  `src/clacoto/project/project_run_artifact.py`) without query values.
- `--root` selects another project root.

Exit codes: `0` — the query ran; `1` — a refusal (an edit without `--allow-write`, prod
read-only, or a database refusal); `2` — wrong environment, service, key, or arguments; `70` —
an unhandled failure from the dispatcher.

## 3. How it works

`project_db_query` asks `project_env_registry` for the environment and `project_service_registry`
for the service. The host is the `db` role; the port is `_MYSQL_PORT` (default `3306`); the user
and password come from `_MYSQL_USER` and `_MYSQL_PASSWORD`, and `_MYSQL_SSL` enables SSL when it
is `1`, `true`, `yes`, or `require`; `_WIREGUARD` names the tunnel. The database name comes from the
environment registry first, then from the service's `database` field. Credentials come from
`project_keys`, which reads the main checkout's `.env`/`.env.local`; values are passed to the
driver, not printed. The production read-only flag is checked before an edit; `--allow-write`
cannot override a registry that forbids writes. Without registries `project_db_query` raises
`ValueError` naming the missing declaration file; it guesses neither addresses nor accounts.

`--save` stores the query, environment, service, columns, row count, affected count, and a save
timestamp, not parameter values or credentials. Traces go to `~/.cache/<project>/runs/` through
`project_run_save`: one timestamped file per launch, mode `0600` in a `0700` directory, a
collision gets a suffix and is never overwritten. Only the metadata dictionary is written —
secret values must not enter it. The trace path is printed to stderr.

## 4. Worked example

```bash
python -m clacoto.project.project_db \
  'select id, email from user where id = %s' \
  --env stage --service user --param 7 --limit 5 --style json
```

Then save the same query as a trace:

```bash
python -m clacoto.project.project_db \
  'select count(*) as n from user where email like %s' \
  --env stage --service user --param '%@example.test' --save
```

If the query is a write, name the intent explicitly:

```bash
python -m clacoto.project.project_db \
  'update user set role = %s where id = %s' \
  --env dev --service user --param admin --param 7 --allow-write
```

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `the environment registry is not declared` | Fill `.clacoto/tools/clacoto_/clacoto_env.py`; see [`project_env.md`](project_env.md). |
| `there is no database for the service` | The environment registry has no database and the service has no `database` field; add one. |
| `there is no key ...` | The `<PREFIX>_<ENV>_<FIELD>` key is absent from the main checkout's `.env`/`.env.local`. |
| Production write refused with `1` | `prod_read_only` is on. This is a refusal, not a crash; change the workflow, not the flag. |
| `%s` placeholder error | The SQL uses another placeholder style, or the number of `--param` values does not match. |
| `--save` contains no values | That is intentional: the trace records the call shape, not secrets or user data. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          727f89f9
project_db    d30a8a3e
-->
