# Project containers — commands, code and checks inside a compose service

> A command or a piece of code in a compose service without a hand-built `docker compose exec`,
> without the client's noise and without a password in the process list. The `docker_` and
> `state_` tools address the service from the project root and return a JSON answer, not an
> exception.

Search: run command in compose service, python inside container, restart and wait for service, check container logs, watch a database value

## 1. Before you start

The stack is addressed from the **main deployment** (`config_root_main_root()`) — the
orchestrator remembers the project by the directory where it was raised, and a worktree is a
different directory for it. The container stack is the partner of a one-off action: the
database, the panel and the worker live in containers, and a question to them without a
module turns into a compound command with the password `grep`ed from `.env`, the `-p` flag
and the client's noise in the output.

The tools here return `{'code', 'output', 'error'}`. `compose_x` and `docker_compose_python`
take a `timeout`; an exhausted ceiling is an answer too — `{'code': -1}` with words in
`error`, not an exception. `docker compose exec` without a ceiling hangs forever if the
service did not come up and the daemon waits for it, and it hangs not one call but the whole
cycle that calls the container round and round.

## 2. Run a command or code inside the service

1. Run a command in a service: `python -m clacoto_tools.docker_.compose_x <svc> <cmd> [args…]`.
2. Pass a flag from the env: `compose_x <svc> <cmd> -a flag=$NAME`.
3. Give the command a longer ceiling: `compose_x <svc> <cmd> --timeout 900`.
4. Keep the client's noise: `compose_x <svc> <cmd> --no-quiet`.
5. Run Python code inside the service: `python -m clacoto_tools.docker_.docker_compose <svc> -`.
6. Run Python code with a ceiling: `python -m clacoto_tools.docker_.docker_compose <svc> - --timeout 120`.

```bash
python -m clacoto_tools.docker_.compose_x <svc> <cmd> [args…]
```

`compose_x(service, cmd, *, args=None, quiet=('[Warning]',), timeout=600)` runs the command
in the stack's service from the **main deployment**; a `'$NAME'` value in `args` is
substituted from the project's environment. The CLI exit code is non-empty on failure (`0`
only when `code == 0`), so `compose_x … && onward` stops on a failure — intended; whoever
needs the old "always 0" reads `code` from the JSON. `ssh_x(target, script, container='',
args=None, timeout=900)` is the same to a **remote** stack: the script goes by stdin, the
quotes are not eaten, the values do not shine in `ps`.

`docker_compose_python(service, code, *, timeout=120.0, root='')` executes `code` inside the
service: `asyncio.run` is wrapped, `await` is allowed, the value from `return` is printed as
JSON; the answer is the same `{'code', 'output', 'error'}`. The difference from
`project_probe` is fundamental: the probe executes the code **on the host**, substituting the
container addresses with published ports — here the interpreter, the volumes and the
variables are the container itself. Edit the database, the caches or build objects — there,
where they are kept.

## 3. Restart, logs and "did it arrive"

| Task | Call |
|---|---|
| restart and wait until alive | `docker_compose_restart_wait(service, ready='', timeout=90.0, root='')` |
| find a line in fresh logs | `docker_compose_logs_grep(service, pattern='', since='10m', tail=80, root='')` |
| does the container see the edit | `docker_echo(path, must, service=…, app_dir='/app')` |
| current value plus a watch probe | `state_watch(table, where, column)` |

`docker_compose_restart_wait` restarts and waits: `ready` is a regex over the
**fresh-after-restart** logs; without it — the container's state (`running`, and with a
healthcheck — `healthy`); `{'ok', 'state', 'log', 'error'}`, no exception.
`docker_compose_logs_grep` returns the service's log lines with `--since`, by regex;
`docker logs` dumps both streams of the container mixed up (the uvicorn log — stderr, the
`exec` output — stdout), only a time window separates them.

`docker_echo` counts how many times each sign of the edit is visible in the file **inside the
service**: 0 — the container does not see the edit, a restart will not help. `state_watch`
returns `{'value_of': now, 'probe': a finished string for the hourly watch}` — the probe is
assembled from the same arguments as the query.

## 4. Check the result

* Read `code` from the JSON; `0` is success, `-1` is an exhausted ceiling.
* `docker_compose_restart_wait` returns `ok` and the state; a service without a healthcheck
  can be `running` and still have fallen right after start — grep its fresh log.
* `docker_echo` answers with a count, not a yes/no: the mark must appear where expected.
* `state_watch` returns the current value and the probe; use the probe in the hourly watch.

## 5. If it fails

1. **The time ceiling is mandatory, and an exhausted ceiling is an answer too** — `{'code':
   -1}` with words in `error`, not an exception. The same with `ssh_x`: a farm that fell
   asleep would otherwise hold the caller until the kernel's TCP timeout.
2. **`docker_compose_python` reports traceback lines five higher than the piece** — the
   wrapper header has that length. The offset is fixed, so subtract five rather than
   guessing from the release.
3. **`return` prints, without it — only the side output** — the value goes through
   `json.dumps(ensure_ascii=False, default=str)`, so datetime and Decimal arrive as strings;
   the piece's local names from `return` are visible only if they are returned as a
   dictionary.
4. **`ready` is not guessed — a service may not have it** — while it exists (a uvicorn
   "Application startup complete"), we wait for the sign; there is none — we wait for
   `state=running`, and this means only "the process lives", not "the worker works": a
   container that fell at the start after a second of life will stay running on eyes. For
   services without readiness — grep the log after the restart with the same `logs_grep`.
5. **A deployment reports "service not started" while the container runs** — the orchestrator
   keys the project by the main deployment; ask `config_root_main_root()` before searching by
   directory label. The root rules are in [project_runtime.md](project_runtime.md) §4.
