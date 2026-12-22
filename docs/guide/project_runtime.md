# Project runtime — what to run code with in a project and what to ask its database with

> A one-off action in someone else's project stumbles not on the code, but on the environment: where the root is, which
> interpreter, what is in `PYTHONPATH`, at which address the database is and where its password is. The ordinary answer —
> a long compound command `cd … && .venv/bin/python - <<'EOF'` and `docker exec … mysql -p…`;
> it is fragile, loses the exit code and shines the password. The `project_`, `mysql_` and `docker_`
> modules answer these questions once, and a one-off run after that — one short command.

## 1. The environment questions and who answers them

| Question | Answers | Why a hand-made answer is bad |
|--------|----------|----------------------|
| where the project root is | `project_root()` | the process's working directory is not the root: the agent's role starts in the deployment |
| where the root of the **main** deployment is | `project_main_root()` | external systems remember the project by directory, and from the deployment that directory is different |
| with which interpreter | `project_python()` | the system Python does not see the project's dependencies, the import falls |
| what is in `PYTHONPATH` | `project_env()` | without the shared layer nothing from it is imported |
| how to run code | `project_run_python()` | the heredoc breaks on quotes, has no timeout and swallows the exit code |
| which database address is working | `mysql_host_address()` | from inside the containers' network and from outside the address is different |
| how to ask the database | `mysql_query_run()` | the password on the command line is visible in the process list, the output — pseudo-graphics |
| how to give a command to a container | `compose_x()` | the password as a client flag shines in the processes, the output in the client's noise |
| run python inside the container | `docker_compose_python()` | the same heredoc question every time: quotes, output without a format, no timeout |
| restart and make sure it came up | `docker_compose_restart_wait()` | "restart → sleep → hope": a fallen service stays silent, and the caller is already further |
| find yours in the service's fresh logs | `docker_compose_logs_grep()` | a pipeline of `logs` and `grep` with a hand-set `--since` |
| does a raised container see the edit | `docker_echo()` | the same grep over the container by hand every time, without numbers |
| when a string's value will arrive | `state_watch()` | the same mysql client by hand: the password, the encoding, someone else's time zone |

The dependency between them is one-way: `mysql_` asks the directory of `project_`, there is no
feedback. So `project_` works where there is no database at all.

## 2. Checking the environment — before writing the code

```bash
python <shared layer>/project_/project_.py root      # the project root
python <shared layer>/project_/project_.py python    # what to run with
python <shared layer>/mysql_/mysql_query.py address  # the database address, the database name, the user
```

The first two commands need neither dependencies nor settings — only the standard library;
they always answer, even in an empty environment. The third already reads the project's settings and probes
the connection: it is itself the check that the database is reachable from here at all.

The `root` answer matched the working directory — an ordinary copy; differs — a deployment (`worktree`),
and further it matters which of the two roots to ask (see § 4 and Pitfalls № 5).

## 3. Ways to run code — choose by the task

| Task | With what | Why |
|--------|-----|--------|
| an expression in one or two lines | `project_run.py -c '…'` | no file and no temporary paths |
| the same, but with `await` | `project_run.py -a '…'` | the `asyncio.run` wrapper is appended itself |
| a finished file | `project_run.py <file> [args]` | the same interpreter and path as the project's |
| a module or tests | `project_run.py -m <module> [args]` | the module's entry point in the project's environment |
| long code | `project_run.py -` | the text from the standard input: the shell's quotes do not participate |
| a run from your own code | `project_run_python(...)` | returns the exit code, not the text |
| need the container's environment: its interpreter, paths, variables | `python3 -m clacoto_tools.docker_.docker_compose <svc> -` | the answer is taken on the spot of the battle, not on a host with dragged addresses, like `project_probe`'s |

The timeout is on **by default**, not by request: a one-off run that hung would otherwise
hold the caller forever. The process killed by timeout gives code `124` — the same as the
system utility `timeout`, so the caller does not have to remember a special number.

## 4. The tools of this repository

### `project_` — the environment (file `src/clacoto/project/project_.py`)

| Function | Contract |
|---------|----------|
| `project_root() -> Path` | the project root; for a deployment — the root of the deployment itself |
| `project_main_root(root=None) -> Path` | the root of the main deployment, one per project and all its deployments; outside git — the same as `project_root()`; `root` — the same layout for a **neighboring** checkout, so that tools aimed at someone else's project do not have to repeat it |
| `project_python() -> Path` | the interpreter: the active environment, then `.venv`/`venv` of the root, then `.venv` of the main deployment, then the current |
| `project_env(extra=None) -> dict` | a copy of the environment with `PYTHONPATH` from the root and the shared library layer |

```bash
python <shared layer>/project_/project_.py {root|main-root|python|env}
```

The root is computed **from the position of the file itself**, not from the working directory and not from git:
the module lies in the shared layer inside the project, and the number of steps to the root from it is always the same.
So the answer does not depend on where the process was started from — and the agent's working directory
almost never matches the root.

The two roots differ only in a deployment, and the difference is not cosmetic: everything that remembers
the project **by directory** (the container orchestrator first of all) knows only the main one.
The rule is simple: yours — from `project_root()`, someone else's — from `project_main_root()`.

### `project_run` — the one-off run (file `src/clacoto/project/project_run.py`)

| Function | Contract |
|---------|----------|
| `project_run_python(source='', path='', module='', argv=None, is_async=False, timeout=0) -> int` | exactly one source of the three; returns the exit code, `124` — killed by timeout |

```bash
python <shared layer>/project_/project_run.py -c 'print(1)'
python <shared layer>/project_/project_run.py -a 'print(await coro())'
python <shared layer>/project_/project_run.py -m <module> -- --module-flag
echo 'print(1)' | python <shared layer>/project_/project_run.py -
```

The output is not intercepted: the child process writes straight into the same stream, so a long
run is visible as it goes, not one sheet at the end.

### `mysql_host` — the database address (file `clacoto_tools/mysql_/mysql_host.py`)

| Function | Contract |
|---------|----------|
| `mysql_host_address(timeout=2.0, root='') -> tuple` | `(host, port)`: the address from the settings if it answers, otherwise the loop and the port published outward; `root` — a neighboring checkout |
| `mysql_host_container(root='') -> str` | the name of this project's database container (or of `root`) or an empty string |

The container is searched **by the project's directory** — by the label the orchestrator sets itself — and not
by the name. Projects have their own names, and there are several databases on the machine: guessing by name sooner or later
leads into someone else's database, and this will be noticeable only after the write. The directory is taken from
the main deployment, so from a deployment the search also finds the container.

The `root` argument aims the same functions at a **neighboring checkout**: the address, the port and the account
are taken from its `.env` (via `config_setting`), the container is searched by its directory. Without it
the habit of "glancing into the neighbor's database" stays `docker exec <neighbor> mysql -p…` with the password in `ps`.

### `mysql_query` — the query (file `clacoto_tools/mysql_/mysql_query.py`)

| Function | Contract |
|---------|----------|
| `mysql_query_run(sql, params=(), limit=0, root='', profile='', database='') -> dict` | `{'columns': [...], 'rows': [{column: value}], 'affected': N}`; `root` — a neighboring checkout, `profile` — a remote database from `MYSQL_<PROFILE>_*`, `database` — override the database name |
| `mysql_query_target(root='', profile='') -> dict` | where the connection will go: `host`, `port`, `user`, `password`, `database`, `ssl` |
| `mysql_query_read_only(sql) -> bool` | does the query change the data — by the first word |
| `mysql_query_format(result, style='table') -> str` | `table` for a human, `json` for code, `csv` into a pipeline |
| `mysql_query_await(sql, after='', timeout=90, interval=2, root='', profile='', database='') -> dict` | wait for the answer to change instead of sleeping: `{'ok', 'baseline', 'value', 'rounds', 'seconds'}`; the first cell of the first row is compared — set it on a scalar (`MAX(id)`, `MAX(snapshot_at)`) |

```bash
python <shared layer>/mysql_/mysql_query.py address
python <shared layer>/mysql_/mysql_query.py tables
python <shared layer>/mysql_/mysql_query.py columns <table>
python <shared layer>/mysql_/mysql_query.py sql 'select … limit 10' [--format json|csv] [--limit N]
python <shared layer>/mysql_/mysql_query.py sql '<query that changes data>' --write
python <shared layer>/mysql_/mysql_query.py tables --root ../<neighboring project>   # someone else's database, your own .env/container
python <shared layer>/mysql_/mysql_query.py await 'select max(id) from t' [--after 41] [--timeout 90]   # wait for the change
python <shared layer>/mysql_/mysql_query.py sql 'show databases' --profile stage                         # the environment's remote database
python <shared layer>/mysql_/mysql_query.py tables --profile dev --database <database>
```

**The profile — the environment's remote database** (the dev/stage server, which one goes to directly, often
only under VPN). Keys in `.env.local` of the current directory: `MYSQL_<NAME>_HOST`, `_PORT`,
`_USER`, `_PASSWORD`, `_DATABASE` (may be empty — then `--database`), `_SSL=1` — TLS without
certificate checking (Workbench "Use SSL: Require"). The container is not searched; the port does not
answer — the error is "VPN on?", not "is the compose up". ⚠ `--write` into a profile —
an edit of the shared environment.

`MYSQL_<NAME>_WIREGUARD=<config>` — a database behind a VPN **without a VPN on the machine**: with a switched-off
system `wg0` a userspace tunnel is raised for the time of the query (`net_wireguard_tcp`,
`wireproxy`, without root, ~0.8 s); with a raised `wg0` we go through it — the same key in two
tunnels at once the server tears. The device and the pitfalls — `clacoto-tools/docs/tool/net_wireguard.md`.

The credentials are taken from the project's settings and go into the driver as connection parameters —
they are not on the command line, and in the process list they are not visible. A query that changes data,
without `--write` is rejected before the connection: a one-off run by its nature is made in a hurry,
and a typo in it costs more than an extra word in the command.

### `compose_x` — a command to a container (file `clacoto_tools/docker_/compose_x.py`)

| Function | Contract |
|---------|----------|
| `compose_x(service, cmd, args=None, quiet=('[Warning]',), timeout=600) -> dict` | `{'code', 'output', 'error'}` in the stack's service from the **main deployment**; a `'$NAME'` value in `args` is substituted from the project's environment |
| `ssh_x(target, script, container='', args=None, timeout=900) -> dict` | the same to a **remote** stack: the script goes by stdin, the quotes are not eaten, the values do not shine in `ps` |

The container stack — the partner of a one-off action: the database, the panel, the worker live in
containers, and a question to them without a module turns into a compound command with
the password `grep`ed from `.env`, the `-p` flag (the processes see everything) and the client's
noise in the output. `compose_x` takes this on: the substitution from the environment,
the noise thrown away, the exit code — an answer, not an exception.

⚠ **The time ceiling is mandatory, and an exhausted ceiling is an answer too**:
`{'code': -1}` with words in `error`, not an exception. `docker compose exec`
without a ceiling hangs forever if the service did not come up and the daemon waits for it — and
it hangs not one call, but the whole cycle that calls the container round and round. The same with
`ssh_x`: a farm that fell asleep would otherwise hold the caller until the kernel's TCP timeout.

⚠ **In the CLI the exit code is now non-empty on failure** (`0` only when
`code == 0`). A script of the form `compose_x … && onward` stops going further on a failure
because of this — that is intended; whoever needs the old "always 0"
reads `code` from the JSON.

### `docker_compose_python` — code inside the container (file `clacoto_tools/docker_/docker_compose.py`)

| Function | Contract |
|---------|----------|
| `docker_compose_python(service, code, *, timeout=120.0, root='') -> dict` | `code` is executed inside the service: `asyncio.run` is wrapped, `await` is allowed, the value from `return` is printed as JSON; the answer — the same `{'code', 'output', 'error'}` as `compose_x`'s |

The difference from `project_probe` is fundamental, and confusing them is expensive: the probe executes
the code **on the host**, substituting the container addresses with published ports — whereas
here the interpreter, the volumes and the variables are the container itself, that is the prod without
approach. Edit the database, the caches or build objects — there, where they are kept.

⚠ **The line numbering in the traceback shifts by 5** — the size of the wrapper's header. The shift
is constant: the piece's line + 5, not floating from version to version.

⚠ **`return` prints, without it — only the side output.** The value goes through
`json.dumps(ensure_ascii=False, default=str)`, so datetime and Decimal
arrive as strings; but the piece's local names from `return` are visible only if they are
returned as a dictionary.

### `docker_compose_restart_wait` / `docker_compose_logs_grep` (file `clacoto_tools/docker_/docker_compose_ops.py`)

| Function | Contract |
|---------|----------|
| `docker_compose_restart_wait(service, ready='', timeout=90.0, root='') -> dict` | the restart and the waiting: `ready` — a regex over the **fresh-after-restart** logs; without it — the container's state (`running`, and with a healthcheck — `healthy`); `{'ok', 'state', 'log', 'error'}`, no exception |
| `docker_compose_logs_grep(service, pattern='', since='10m', tail=80, root='') -> dict` | the service's log lines with `--since`, by regex; `docker logs` dumps both streams of the container mixed up (the uvicorn log — stderr, the `exec` output — stdout), only a time window separates them |

⚠ **`ready` is not guessed — a service may not have it.** While it exists (in
MyApp it is the uvicorn string "Application startup complete"), we wait for the sign; there is none —
we wait for `state=running`, and this means only "the process lives", not "the worker works":
a container that fell at the start after a second of life will stay running on
eyes. For services without readiness — grep the log after the restart with the same
`logs_grep`.

### The eyes-on edit and the line under a watch (`clacoto_tools/docker_/docker_echo.py`, `clacoto_tools/state_/state_watch.py`)

| Function | Contract |
|---------|----------|
| `docker_echo(path, must, service=…, app_dir='/app') -> dict` | how many times each sign of the edit is visible in the file **inside the service**: 0 — the container does not see the edit, a restart will not help |
| `state_watch(table, where, column) -> dict` | `{'value_of': now, 'probe': a finished string for the hourly watch}` — the probe is given assembled from the same arguments as the query |

Both — about "did it arrive": the first answers by a number that the mounting and the image assembled
exactly the edit; the second — that the database's string is already in the needed state, and what to
watch it with while the worker does its job.

## 5. The checklist "make a one-off action in a project"

1. `project_.py root` — is it the right project, and is it not a deployment.
2. The code — via `project_run.py`, not a compound command with `cd` and a heredoc.
3. More than five lines of code — give it through the standard input (`-`), not in quotes.
4. The database — `mysql_query.py address`; did not answer — is the orchestrator up, the question is not to the module.
5. A reading query — right away with a `limit`: a one-off run easily pulls a million rows into its own output.
6. A changing query — first the same condition in a `select`, and only then with `--write`.

## Pitfalls

1. **`ModuleNotFoundError` on the very first import, although the file is run from the project's root** —
   running a module file directly by path puts **its directory** into the search path, not the project's
   root, and the shared library layer becomes invisible. Run such modules through
   `project_run.py -m <module>`: it assembles the `PYTHONPATH` itself. Entry points that must
   work standalone fix their search path themselves, in the first lines.
2. **A flag written after the target goes to the wrong one** — the argument
   parsing takes the positional target before the remainder, so `-m <module> --flag`
   ends with a complaint of the launcher itself about an unfamiliar flag. The `--` separator gives
   everything after it to the child program: `-m <module> -- --flag`.
3. **A compound command with `cd` and a heredoc breaks on quotes** — code with apostrophes and
   `$` inside the shell's single quotes does not live, and the escaping multiplies with every
   level. The standard input (`-`) removes the question entirely: the shell does not parse the text.
4. **The run "passed", although the code fell** — the compound command returns the status of the last
   link, and an error inside is lost. `project_run_python()` returns the exit code of the
   child process, and `124` separates a fall from a timeout kill.
5. **From a deployment the orchestrator answers "service not started", although the container works** —
   it remembers the project by the directory where it was raised, and the deployment's directory is someone else's for it.
   Ask `project_main_root()`; the container search by the directory label is made exactly so.
6. **The database address from the settings does not answer from the developer's machine** — this is not a brokenness: the settings
   describe the database as the application sees it **inside** the containers' network. From outside the same
   port is published under another number; `mysql_host_address()` tries both in turn.
7. **The password on the command line** — it is visible to everyone in the process list and settles in the shell's history.
   Go to the database through the module, not through the orchestrator's client with a password flag.
8. **The query output cannot be parsed machine-wise** — the client's pseudo-graphics is not
   meant for this. `--format json` gives a parsable answer, `--format csv` — a pipeline one.
9. **A foreign variable value is already in the process's environment** — the `.env` is laid
   over it, but does not overwrite an already existing variable: the harness and the launching
   process have their own `MYSQL_*`, and the verdict "the database did not let us in" turns out to be someone else's time zone or
   someone else's database name. In the check — remove it (`env -u`) or pass it explicitly.
10. **The shared layer in a separate checkout sees the wrong `.env`** — the root is taken from the position of
     its own file, and in a separate checkout that is the checkout's parent, not the project: the credentials
     and the addresses are laid on a concrete project only when the layer is connected as a submodule.
