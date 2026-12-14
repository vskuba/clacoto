# Mysql remote — a one-off query to the production database

> `src/clacoto/mysql_/mysql_remote.py`: the SQL travels to prod through stdin,
> credentials are read on that machine from its `.env`, and the answer comes
> back as a table without client noise. Schema reconnaissance (`tables`/
> `columns`/`find`) — the same three questions as `mysql_schema`, only asked of
> the live prod.

    PYTHONPATH=.clacoto/core python3 src/clacoto/mysql_/mysql_remote.py 'SELECT NOW()' \
        --target rhapsody-prod --container dating_mysql --env .env.prod --dir datingai
    PYTHONPATH=.clacoto/core python3 -c "from mysql_.mysql_remote import mysql_remote_find; \
        print(mysql_remote_find('rhapsody-prod', 'first', container='dating_mysql', \
        env_file='.env.prod', app_dir='datingai'))"

## 1. Why

The habit of "taking a look at prod" was rewritten every time, and every time
with a mistake:

```bash
cat probe.sql | ssh host 'cd ~/app && set -a && . ./.env.prod && set +a && \
    docker exec -i -e MYSQL_PWD="$MYSQL_PASSWORD" container mysql -t \
    --default-character-set=utf8mb4 -u"$MYSQL_USER" database' 2>/dev/null | grep -v 'bind \['
```

That line has five places to miss, and all five already cost a round: without
`--default-character-set` Cyrillic in a JSON column answers "Invalid JSON path
expression"; without `-t` the answer arrives as unreadable tabs; `.env` without
`set -a` does not export the variables; and `2>/dev/null` silences even the
database's real error. Once `created_at` was written instead of `first_at` — and
the script went silent midway, because mysql abandons the file at the first
error and stderr was silenced.

Local twins do not reach the prod: `mysql_query` has `pymysql` knock on its own
database at the address from the local `.env`, and `compose_x` visits its own
machine's compose. There is exactly one road to the prod database — ssh, and it
serves here for all queries and reconnaissance alike.

## 2. Structure

Three layers, each with its own job:

| Layer | Who | What it does |
|------|-----|-----------|
| the road | `ssh_.ssh_x` | the script goes through stdin — quotes are not eaten, values do not appear in `ps` |
| credentials | `set -a && . ./.env*` on the machine itself | the secret never leaves prod and is not substituted from the local side |
| client | `docker exec -i … mysql` inside the script | encoding enabled, `-t`/`-N -B` on choice, noise damped by `quiet` |

The SQL travels as the `CLACOTO_SQL` variable and `printf` — it does not pass
through command-line arguments at all, only through the environment.

Reconnaissance is the same move, only with `-N -B` for parsing. `find` answers
"which of the forty tables holds the timestamp" with one `information_schema`
query instead of cycling through `DESCRIBE`; it is exactly the reconnaissance
that saves you from `Unknown column` before editing the query, not after the
second miss.

## Pitfalls

⚠ **A bare file name for `.` under POSIX searches PATH, not the directory.**
From `cd app_dir` to sourcing, the path arrives, and `. .env.prod` without `./`
answers `not found` precisely on prod with dash. Relativity is judged by the
absence of `/` in the name: the file `.env.prod` itself starts with a dot — by
the first character, an early version took it for an already relative path.

⚠ **Editing the prod database — only explicitly.** Without `write=True` only
reading first words go through; the return code is `-2` with a word in `error`,
not an exception: an inspection must not be able to accidentally tweak living
people.

⚠ **`--dir` parses `~/` only at the beginning**, the rest is quoted as-is:
`shlex.quote` does not expand the tilde.

⚠ **Noise is damped by the `MYSQL_REMOTE_QUIET` list** (the ssh session, the
client's `[Warning]`, `bind [` lines). `--no-quiet` does not apply to them; if
the client starts printing something new — do not remove the old marker, append
the new one.

⚠ **The `LIKE` mask is filtered to `[_%a-z0-9]` characters** — in `find` and
`tables`. Case-insensitive search goes `LOWER()` on both sides; Cyrillic in
table-name reconnaissance deliberately does not work: schema labels are Latin.
