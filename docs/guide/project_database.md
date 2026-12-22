# Project database — which address answers and how to query it

> A one-off query to the project database without a password on the command line, without the
> client's pseudo-graphics and with a safe default for writes. The `mysql_` tools take the
> address, the credentials and the format from the project's settings; a profile reaches a
> remote environment.

Search: query project database, mysql host address, one-off sql query, database profile remote, wait for a database value

## 1. Before you start

The credentials and the database name come from the project's settings; a query goes through
the module, not through a client with a password flag. The address is not one answer: from
inside the containers' network and from the developer's machine it differs. Ask the module:

```bash
python <shared layer>/clacoto-tools/clacoto_tools/mysql_/mysql_query.py address
```

`mysql_host_address(timeout=2.0, root='')` returns `(host, port)`: the address from the
settings if it answers, otherwise the loop and the port published outward. `root` aims the
same functions at a **neighboring checkout**: the address, the port and the account are taken
from its `.env`, the container is searched by its directory. Without it the habit of
"glancing into the neighbor's database" stays `docker exec <neighbor> mysql -p…` with the
password in `ps`.

`mysql_host_container(root='')` returns the name of this project's database container (or of
`root`), or an empty string. The container is searched **by the project's directory** — by
the label the orchestrator sets itself — and not by name. Projects have their own names, and
there are several databases on the machine: guessing by name sooner or later leads into
someone else's database, and this will be noticeable only after the write. The directory is
taken from the main deployment, so from a deployment the search also finds the container.

## 2. Query the database

| Task | Command |
|---|---|
| where the connection goes | `mysql_query.py address` |
| list tables | `mysql_query.py tables` |
| columns of a table | `mysql_query.py columns <table>` |
| run a query | `mysql_query.py sql 'select … limit 10' [--format json\|csv] [--limit N]` |
| allow a changing query | `mysql_query.py sql '<query that changes data>' --write` |
| neighboring checkout | `mysql_query.py tables --root ../<neighboring project>` |
| wait for a value to change | `mysql_query.py await 'select max(id) from t' [--after 41] [--timeout 90]` |
| a remote profile | `mysql_query.py sql 'show databases' --profile stage` |
| another database name | `mysql_query.py tables --profile dev --database <database>` |

From Python: `mysql_query_run(sql, params=(), limit=0, root='', profile='', database='')`
returns `{'columns': [...], 'rows': [{column: value}], 'affected': N}`;
`mysql_query_target(root='', profile='')` shows where the connection will go (including
`ssl` and `wireguard`); `mysql_query_format(result, style='table')` renders `table`, `json`
or `csv`; `mysql_query_read_only(sql)` judges a query by its first word. A query that changes
data without `--write` is rejected before the connection: a one-off run is made in a hurry,
and a typo in it costs more than an extra word in the command.

**`mysql_query_await`** waits for the answer to change instead of sleeping:
`{'ok', 'baseline', 'value', 'rounds', 'seconds'}`. The first cell of the first row is
compared — set it on a scalar (`MAX(id)`, `MAX(snapshot_at)`).

**The profile — the environment's remote database** (the dev/stage server, often only under
VPN). Keys in `.env.local` of the current directory: `MYSQL_<NAME>_HOST`, `_PORT`, `_USER`,
`_PASSWORD`, `_DATABASE` (may be empty — then `--database`), `_SSL=1` — TLS without
certificate checking. The container is not searched; the port does not answer — the error is
"VPN on?", not "is the compose up". `--write` into a profile is an edit of the shared
environment.

`MYSQL_<NAME>_WIREGUARD=<config>` — a database behind a VPN **without a VPN on the machine**:
with a switched-off system `wg0` a userspace tunnel is raised for the time of the query
(`net_wireguard_tcp`, `wireproxy`, without root, ~0.8 s); with a raised `wg0` we go through
it — the same key in two tunnels at once the server tears. The device and the pitfalls —
`clacoto-tools/docs/tool/net_wireguard.md`.

## 3. Check the result

* `address` answers and `tables` lists — the connection works.
* A reading query right away with `--limit`: a one-off run easily pulls a million rows into
  its own output.
* A changing query — first the same condition in a `select`, and only then with `--write`.
* `--format json` gives a parsable answer, `--format csv` — a pipeline one.

## 4. If it fails

1. **The database address from the settings does not answer from the developer's machine** —
   this is not brokenness: the settings describe the database as the application sees it
   **inside** the containers' network. From outside the same port is published under another
   number; `mysql_host_address()` tries both in turn.
2. **The password on the command line** — it is visible to everyone in the process list and
   settles in the shell's history. Go through the module, not through the orchestrator's
   client with a password flag.
3. **A foreign variable value is already in the process's environment** — the `.env` is laid
   over it, but does not overwrite an already existing variable: the harness and the launching
   process have their own `MYSQL_*`, and "the database did not let us in" turns out to be
   someone else's time zone or database name. In the check — remove it (`env -u`) or pass it
   explicitly; `project_run.py --strip 'MYSQL_*'` does the same for a child run.
4. **A profile does not answer** — check the VPN and the `.env.local` keys; the profile never
   searches containers. The error is "VPN on?", not "is the compose up".
