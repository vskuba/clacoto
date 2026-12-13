# Mysql remote — a one-off query to the prod database

> `tools/data/mysql_/mysql_remote.py`: the SQL reaches prod through stdin, the credentials are read
> on that machine from its own `.env`, the answer comes as a table without client noise.
> Schema scouting (`tables`/`columns`/`find`) — the same three questions as
> `mysql_schema` has, only asked of a live prod.

    PYTHONPATH=.clacoto/core python3 tools/data/mysql_/mysql_remote.py 'SELECT NOW()' \
        --target rhapsody-prod --container dating_mysql --env .env.prod --dir datingai
    PYTHONPATH=.clacoto/core python3 -c "from mysql_.mysql_remote import mysql_remote_find; \
        print(mysql_remote_find('rhapsody-prod', 'first', container='dating_mysql', \
        env_file='.env.prod', app_dir='datingai'))"

## 1. Why

The habit of "looking on prod" was written anew every time and every time with
a mistake:

```bash
cat probe.sql | ssh host 'cd ~/app && set -a && . ./.env.prod && set +a && \
    docker exec -i -e MYSQL_PWD="$MYSQL_PASSWORD" container mysql -t \
    --default-character-set=utf8mb4 -u"$MYSQL_USER" database' 2>/dev/null | grep -v 'bind \['
```

This line has five places to miss, and all five already cost a round: without
`--default-character-set` Cyrillic in a JSON column answers "Invalid JSON path
expression", without `-t` the answer travels in unreadable tabs, `.env` without `set -a` does not
export variables, and `2>/dev/null` muffles even a real database error.
Once they wrote `created_at` instead of `first_at` — and the script fell silent mid-way,
because mysql drops the file on the first error, and stderr was muffled.

Local doubles do not reach prod: `mysql_query` knocks with `pymysql` into
its own database by the address from the local `.env`, `compose_x` goes into its own
machine's compose. There is one road to the prod database — ssh, and it is here one
for all queries and scouts.

## 2. Build

Three layers, each with its own job:

| Layer | Who | What it does |
|------|-----|-----------|
| the road | `ssh_.ssh_x` | the script leaves through stdin — quotes are not eaten, no values in `ps` |
| credentials | `set -a && . ./.env*` on the machine itself | the secret does not leave prod and is not substituted from the local side |
| client | `docker exec -i … mysql` inside the script | encoding is on, `-t`/`-N -B` at your choice, noise is quelled by `quiet` |

The SQL arrives via the `CLACOTO_SQL` variable and `printf` — through command-line
arguments it does not pass at all, only through the environment.

The scout — the same move, only `-N -B` for parsing. `find` answers
"which of the forty tables holds the time" with one `information_schema` query
instead of iterating `DESCRIBE`; this is exactly the scout that saves from `Unknown
column` before the query is edited, not after the second miss.

## Rakes

⚠ **A bare file name for `.` POSIX looks by PATH, not in the directory.** From
`cd app_dir` to sourcing the path arrives, and `. .env.prod` without `./` answers
`not found` exactly on prod with dash. Relativeness is judged by the absence
of `/` in the name: the file `.env.prod` itself starts with a dot — by the first letter its
first version mistook it for an already relative path.

⚠ **Editing the prod database — only explicitly.** Without `write=True` only reading
first words leave; the return code is `-2` and a word in `error`, not an exception:
an inspection must not have the chance to accidentally edit live people.

⚠ **`--dir` resolves `~/` only at the start**, the rest is quoted as is:
`shlex.quote` does not expand the tilde.

⚠ **Noise is quelled by the `MYSQL_REMOTE_QUIET` list** (ssh session, client `[Warning]`,
`bind [` lines). `--no-quiet` does not extend to them; if
the client started printing a new one — do not remove the old marker, append a new one.

⚠ **The `LIKE` mask is filtered by the characters `[_%a-z0-9]`** — in `find` and `tables`.
Case-insensitive search goes with `LOWER()` on both sides; Cyrillic in
table-name scouting does not work on purpose: schema labels are Latin.