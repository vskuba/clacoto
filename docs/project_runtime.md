# Project runtime — with what to run code in a project and with what to ask its database

> A one-off action in someone else's project runs aground not on the code but on the environment: where is
> the root, with what interpreter, what is in `PYTHONPATH`, at what address is the database and where is its password. The
> usual answer — a long compound command `cd … && .venv/bin/python - <<'EOF'` and `docker exec … mysql -p…`;
> it is fragile, loses the exit code and shows the password. The `project_`, `mysql_` and `docker_` modules
> answer these questions once, and further a one-off run is one short command.

## 1. The environment questions and who answers them

| Question | Who answers | Why the answer by hand is bad |
|--------|----------|----------------------|
| where is the project's root | `project_root()` | a process's working directory is not the root: an agent role starts in a lay-out |
| where is the **main** lay-out's root | `project_main_root()` | external systems remember a project by its directory, and from a lay-out this directory is different |
| with what interpreter | `project_python()` | the system Python does not see the project's dependencies, an import falls |
| what is in `PYTHONPATH` | `project_env()` | without the common library layer nothing from it imports |
| how to execute code | `project_run_python()` | a heredoc breaks on quotes, has no timeout and mutes the exit code |
| which database address is the working one | `mysql_host_address()` | from inside the containers' network and from outside the address differs |
| how to ask the database | `mysql_query_run()` | a password in the command line is visible in the process list, the output — pseudographics |
| how to give a command to a container | `compose_x()` | a password as a client flag shows in processes, the output is in client noise |
| execute python inside a container | `docker_compose_python()` | the same heredoc question every time: quotes, output without a format, no timeout |
| restart and make sure it rose | `docker_compose_restart_wait()` | "restart → sleep → maybe": a fallen service is silent, and the caller is already further on |
| find one's own in a service's fresh logs | `docker_compose_logs_grep()` | a pipeline of `logs` and `grep` with a by-hand raised `--since` |
| does a raised container see an edit | `docker_echo()` | the same grep over a container every time by hand, without numbers |
| when a string's value will arrive | `state_watch()` | the same mysql client by hand: a password, an encoding, someone else's time zone |

The dependency between them is one-way: `mysql_` asks `project_` for the directory, there is no
reverse link. Therefore `project_` works also where there is no database at all.

## 2. Checking the environment — before writing code

```bash
python <common layer>/project_/project_.py root      # the project's root
python <common layer>/project_/project_.py python    # with what to run
python <common layer>/mysql_/mysql_query.py address  # the database's address, database name, user
```

The first two commands need neither dependencies nor settings — only the standard library;
they answer always, even in an empty environment. The third already reads the project's settings and probes
the link: it is exactly the check that the database is reachable from here at all.

The `root` answer matched the working directory — an ordinary copy; differs — a lay-out (`worktree`),
and further it matters which of the two roots to ask (see § 4 and "Rakes" № 5).

## 3. Ways to execute code — choose by the task

| Task | With what | Why |
|--------|-----|--------|
| an expression of one-two lines | `project_run.py -c '…'` | without a file and without temporary paths |
| the same, but with `await` | `project_run.py -a '…'` | the `asyncio.run` wrapper is appended by itself |
| a ready file | `project_run.py <file> [arguments]` | the same interpreter and path as the project's |
| a module or tests | `project_run.py -m <module> [arguments]` | a module's entry point in the project's environment |
| long code | `project_run.py -` | text from the standard input: the shell's quotes do not participate |
| a run from one's own code | `project_run_python(...)` | returns an exit code, not text |
| the container's environment is needed: its interpreter, paths, variables | `python3 -m docker_.docker_compose <svc> -` | the answer is taken at the place of the fight, not on a host with re-dragged addresses like `project_probe`'s |

The timeout stands **by default**, not by wish: a one-off run that hung would otherwise
hold the caller forever. A process removed on a timeout gives the code `124` — the same as the
system utility `timeout`, so the caller does not have to remember a special number.

## 4. The tools of this repository

### `project_` — the environment (the file `tools/dev/project_/project_.py`)

| Function | Contract |
|---------|----------|
| `project_root() -> Path` | the project's root; for a lay-out — the root of the lay-out itself |
| `project_main_root(root=None) -> Path` | the main lay-out's root, one per project and all its lay-outs; outside git — the same as `project_root()`; `root` — the same layout for a **neighboring** checkout, so tools aimed at someone else's project do not have to repeat it |
| `project_python() -> Path` | the interpreter: the active environment, then the root's `.venv`/`venv`, then the main lay-out's `.venv`, then the current one |
| `project_env(extra=None) -> dict` | an environment copy with a `PYTHONPATH` from the root and the common library layer |

```bash
python <common layer>/project_/project_.py {root|main-root|python|env}
```

The root is computed **from the file's own position**, not from the working directory and not from git:
the module lies in the common layer inside a project, and to the root from it there is always the same number of steps.
Therefore the answer does not depend on where the process was launched from — and an agent's working
directory almost never matches the root.

The two roots differ only in a lay-out, and the difference is not cosmetic: everything that remembers
a project **by directory** (a container orchestrator — first of all) knows only the main one.
The rule is simple: one's own — from `project_root()`, someone else's — from `project_main_root()`.

### `project_run` — a one-off run (the file `tools/dev/project_/project_run.py`)

| Function | Contract |
|---------|----------|
| `project_run_python(source='', path='', module='', argv=None, is_async=False, timeout=0) -> int` | exactly one source of three; returns an exit code, `124` — removed on a timeout |

```bash
python <common layer>/project_/project_run.py -c 'print(1)'
python <common layer>/project_/project_run.py -a 'print(await coro())'
python <common layer>/project_/project_run.py -m <module> -- --module-flag
echo 'print(1)' | python <common layer>/project_/project_run.py -
```

The output is not intercepted: a child process writes straight into the same stream, therefore a long
run is visible as it executes, not as one bedsheet at the end.

### `mysql_host` — the database's address (the file `tools/data/mysql_/mysql_host.py`)

| Function | Contract |
|---------|----------|
| `mysql_host_address(timeout=2.0, root='') -> tuple` | `(host, port)`: an address from the settings, if it answers, otherwise the loopback and the port published outward; `root` — a neighboring checkout |
| `mysql_host_container(root='') -> str` | the name of this project's database container (or `root`'s) or an empty string |

A container is looked for **by the project's directory** — by the label an orchestrator sets itself — and not
by name. The names are projects' own, and there are several databases on a machine: guessing by name sooner or
later leads into someone else's database, and this will be noticed only after a write. The directory is taken from
the main lay-out, therefore from a lay-out the search also finds the container.

The `root` argument aims the same functions at a **neighboring checkout**: the address, port and account
are taken from its `.env` (through `config_setting`), a container is looked for by its directory. Without it
the habit "to peek into a neighbor's database" remains `docker exec <neighbor> mysql -p…` with a password in `ps`.

### `mysql_query` — a query (the file `tools/data/mysql_/mysql_query.py`)

| Function | Contract |
|---------|----------|
| `mysql_query_run(sql, params=(), limit=0, root='', profile='', database='') -> dict` | `{'columns': [...], 'rows': [{column: value}], 'affected': N}`; `root` — a neighboring checkout, `profile` — a remote database from `MYSQL_<PROFILE>_*`, `database` — to override the database's name |
| `mysql_query_target(root='', profile='') -> dict` | where a connection will go: `host`, `port`, `user`, `password`, `database`, `ssl` |
| `mysql_query_read_only(sql) -> bool` | whether a query changes data — by the first word |
| `mysql_query_format(result, style='table') -> str` | `table` for a person, `json` for code, `csv` into a pipeline |
| `mysql_query_await(sql, after='', timeout=90, interval=2, root='', profile='', database='') -> dict` | to wait for a change of the answer instead of a sleep: `{'ok', 'baseline', 'value', 'rounds', 'seconds'}`; the first cell of the first row is compared — it is put onto a scalar (`MAX(id)`, `MAX(snapshot_at)`) |

```bash
python <common layer>/mysql_/mysql_query.py address
python <common layer>/mysql_/mysql_query.py tables
python <common layer>/mysql_/mysql_query.py columns <table>
python <common layer>/mysql_/mysql_query.py sql 'select … limit 10' [--format json|csv] [--limit N]
python <common layer>/mysql_/mysql_query.py sql '<a query changing data>' --write
python <common layer>/mysql_/mysql_query.py tables --root ../<neighboring project>   # someone else's database, its own .env/container
python <common layer>/mysql_/mysql_query.py await 'select max(id) from t' [--after 41] [--timeout 90]   # to await a change
python <common layer>/mysql_/mysql_query.py sql 'show databases' --profile stage                         # an environment's remote database
python <common layer>/mysql_/mysql_query.py tables --profile dev --database <db>
```

**A profile — an environment's remote database** (a server's dev/stage, where one walks directly,
often only from under a VPN). The keys in the current directory's `.env.local`: `MYSQL_<NAME>_HOST`, `_PORT`,
`_USER`, `_PASSWORD`, `_DATABASE` (can be empty — then `--database`), `_SSL=1` — TLS without
a certificate check (Workbench "Use SSL: Require"). A container is not looked for; a port does
not answer — the error "is the VPN on?", not "is the compose raised". ⚠ `--write` into a profile —
an edit of a shared environment.

`MYSQL_<NAME>_WIREGUARD=<config>` — a database behind a VPN **without a VPN onto the machine**: with the system
`wg0` switched off, for the time of a query a userspace tunnel is raised (`net_wireguard_tcp`,
`wireproxy`, without root, ~0.8 s); with a raised `wg0` we go through it — the same key in two
tunnels at once the server tears. The device and the rakes — `docs/net_wireguard.md`.

The credentials are taken from the project's settings and ride off into the driver as connection parameters —
in the command line they are absent, and in the process list they are not visible. A query changing data,
without `--write`, is rejected before connecting: a one-off run by its nature is done in a rush,
and a typo in it costs more than a surplus word in a command.

### `compose_x` — a command to a container (the file `tools/system/docker_/compose_x.py`)

| Function | Contract |
|---------|----------|
| `compose_x(service, cmd, args=None, quiet=('[Warning]',), timeout=600) -> dict` | `{'code', 'output', 'error'}` in a service of the stack from the **main lay-out**; a `'$NAME'` value in `args` is substituted from the project's environment |
| `ssh_x(target, script, container='', args=None, timeout=900) -> dict` | the same to a **remote** stack: a script rides off via stdin, quotes are not eaten, values do not show in `ps` |

A container stack is a partner of a one-off action: the database, panel, worker live in
containers, and a question to them without a module turns into a compound command with
a `grep` of the password from `.env`, a `-p` flag (the processes see everything) and client
noise in the output. `compose_x` takes this onto itself: substitution from the environment,
noise thrown out, an exit code — an answer, not an exception.

⚠ **A time ceiling is mandatory, and an exhausted ceiling is also an answer**:
`{'code': -1}` with words in `error`, not an exception. `docker compose exec`
without a ceiling hangs forever if a service did not rise and the daemon waits for it — and
it hangs not one call, but the whole loop that calls a container lap after lap. The same at
`ssh_x`: a farm that went to sleep would otherwise hold the caller until the kernel's TCP timeout.

⚠ **At the CLI the exit code is now nonempty at a failure** (`0` only when
`code == 0`). A script of the form `compose_x … && further` because of this stops
going further at a failure — that is as intended; whoever needs the former "always 0"
reads `code` from JSON.

### `docker_compose_python` — code inside a container (the file `tools/system/docker_/docker_compose.py`)

| Function | Contract |
|---------|----------|
| `docker_compose_python(service, code, *, timeout=120.0, root='') -> dict` | `code` executes inside a service: `asyncio.run` is wrapped, `await` is allowed, a value from `return` is printed as JSON; the answer — the same `{'code', 'output', 'error'}` as `compose_x`'s |

The difference from `project_probe` is fundamental, and confusing them is expensive: probe executes
code **on the host**, substituting container addresses with published ports — while
here the interpreter, volumes and variables are the container itself, that is prod without
an approximation. It edits the database, caches or builds objects — where they are held.

⚠ **The line numbering in a traceback rides by 5** — the size of the wrapper's header. The shift
is constant: the piece's line + 5, and not floating from version to version.

⚠ **`return` prints, without it — only side output.** A value rides off through
`json.dumps(ensure_ascii=False, default=str)`, so datetime and Decimal
arrive as strings; but also the piece's local names from `return` are visible only if you
return them as a dictionary.

### `docker_compose_restart_wait` / `docker_compose_logs_grep` (the file `tools/system/docker_/docker_compose_ops.py`)

| Function | Contract |
|---------|----------|
| `docker_compose_restart_wait(service, ready='', timeout=90.0, root='') -> dict` | a restart and a wait: `ready` — a regex over logs **fresh after the restart**; without it — a container's state (`running`, and with a healthcheck — `healthy`); `{'ok', 'state', 'log', 'error'}`, no exception |
| `docker_compose_logs_grep(service, pattern='', since='10m', tail=80, root='') -> dict` | a service's log lines with `--since`, by a regex; `docker logs` dumps both of a container's streams in a jumble (the uvicorn log — stderr, an `exec`'s output — stdout), only the time window separates them |

⚠ **`ready` is not guessed — a service may not have it.** While it is there (in
MyApp that is the uvicorn line "Application startup complete"), we wait for the sign; if not —
we wait for `state=running`, and that means only "the process is alive", not "the worker is working":
a container that fell at start after a second of life will stay running
to the eye. For services without readiness — grep the log after a restart with the same
`logs_grep`.

### An eyes-on edit and a string under a guard (`tools/system/docker_/docker_echo.py`, `tools/system/state/state_watch.py`)

| Function | Contract |
|---------|----------|
| `docker_echo(path, must, service=…, app_dir='/app') -> dict` | how many times each sign of an edit is visible in the file **inside a service**: 0 — the container does not see the edit, a restart will not help |
| `state_watch(table, where, column) -> dict` | `{'value_of': now, 'probe': a line ready for the clock guard}` — the probe is given assembled from the same arguments as the query |

Both are about "did it arrive": the first answers with a number that the mounting and the image assembled
exactly the edit; the second — that the database's row is already in the needed state, and with what to
guard it while a worker does its work.

## 5. A checklist "to do a one-off action in a project"

1. `project_.py root` — is it the right project, and is it a lay-out or not.
2. Code — through `project_run.py`, not with a compound command with `cd` and a heredoc.
3. More than five lines of code — give it through the standard input (`-`), not in quotes.
4. The database — `mysql_query.py address`; did not answer — is the orchestrator raised, the question is not to the module.
5. A reading query — right away with a `limit`: a one-off run easily pulls a million rows into its own output.
6. A changing query — first with the same condition in a `select`, and only then with `--write`.

## Rakes

1. **`ModuleNotFoundError` at the very first import, although the file was launched from the project's root** —
   launching a module's file directly by path puts **its directory** into the search path, not the project's
   root, and the common library layer becomes invisible. Run such modules through
   `project_run.py -m <module>`: it is what assembles the `PYTHONPATH`. Entry points that are obliged
   to work on their own fix their search path themselves, with the first lines.
2. **A flag written after the target rides off not to whom it was meant for** — in the argument
   parsing a positional target takes its own before the remainder, therefore `-m <module> --flag`
   ends with the launcher's own complaint about an unknown flag. The separator `--` gives
   everything after it to the child program: `-m <module> -- --flag`.
3. **A compound command with `cd` and a heredoc breaks on quotes** — code with apostrophes and
   `$` inside does not live in single shell quotes, and escaping multiplies with every
   level. The standard input (`-`) removes the question entirely: the shell does not parse text.
4. **A run "passed", although the code fell** — a compound command returns the status of the last
   link, and an error inside is lost. `project_run_python()` returns the exit code of a
   child process, and `124` tells a fall apart from a removal on timeout.
5. **From a lay-out the orchestrator answers "the service is not running", although a container is working** —
   it remembers a project by the directory where it was raised, and a lay-out's directory is foreign to it.
   Ask `project_main_root()`; the search of a container by a directory label is built exactly that way.
6. **The database's address from the settings does not answer from a developer's machine** — that is not a breakage: the settings
   describe the database as the application sees it **inside** the containers' network. Outside, the same
   port is published under a different number; `mysql_host_address()` tries both in turn.
7. **A password in the command line** — visible to everyone in the process list and settles in the shell's
   history. Walk to the database through a module, not through an orchestrator's client with a password flag.
8. **A query's output cannot be parsed mechanically** — a client's pseudographics is not meant for it
   exactly. `--format json` gives a parseable answer, `--format csv` — a pipeline's.
9. **Someone else's variable value already stands in the process's environment** — `.env` is laid
   on top, but does not overwrite an already existing variable: a harness and the launching
   process have their own `MYSQL_*`, and the verdict "the database did not let in" turns out to be
   someone else's time zone or someone else's database name. In a check — remove (`env -u`) or pass explicitly.
10. **The common layer in a separate checkout sees a different `.env`** — the root is taken from the position
    of one's own file, and for a separate checkout that is the checkout's parent, not a project: the credentials
    and addresses are laid onto a concrete project only when the layer is connected as a submodule.