# Docker Compose — run a command or Python in a service, restart with readiness, read the log

> Work inside the compose stack from the project root: substitute env values into arguments, run Python with the service interpreter, confirm a restart, and count whether the container sees an edit.

Search: run command inside compose service, python code with service interpreter, restart compose service and wait, container sees my edit, compose logs since edit, docker logs of a container on a remote host

## 1. What it is for

Four modules cover the edit-and-check loop, a fifth reads a log on another host. `compose_x` runs a command in a service container, substitutes `$NAME` values in flags passed
through `args` or `--arg` from the project environment, and returns the exit code. `docker_compose` sends Python code to the service interpreter, adds `asyncio.run` and prints
the return value as JSON. `docker_compose_ops` restarts a service and waits for readiness, or
reads journal lines by pattern. `docker_echo` counts matching lines for each edit mark in a file
inside the container. `docker_remote_logs` reads the log of a container on a server over ssh.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.compose_x app_mysql -- mysql --default-character-set=utf8mb4 -e "SELECT 1"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_compose app "from app.db import ping; return await ping()"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_compose_ops restart app --ready "listening on"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_compose_ops logs app --grep "ERROR" --since 5m
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_echo src/app.py --service app --must "new_marker"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_remote_logs my-server app-worker --since 2h --grep "ERROR|Traceback"
```

`compose_x` returns the command's exit code in its JSON answer. Flags passed with `--arg` are
inserted before the command; a `$NAME` value is taken from the environment. Flags in the command
part are passed as written. `compose_x` drops `[Warning]` lines unless `--no-quiet`; its timeout
defaults to 600 seconds. `docker_compose` accepts `-` or an empty code as stdin. `docker_echo`
maps the project path under `/app`, counts matching lines for each `--must` mark, and exits with
the number of marks not seen (capped 125); a mark in a missing file gets `null`.
`docker_compose_ops restart` waits by a ready line or the container status, never by a fixed
sleep; its timeout defaults to 90 seconds. `logs --since` uses docker's relative or timestamp
format (`5m`, `1h`, ISO), and `--tail` defaults to 80. `docker_remote_logs` takes the same
`--since` plus `--until`, reads both output streams, filters on your side with a Python regular
expression, and prints how many lines matched; `--tail` defaults to 200.

## 3. Worked example

After editing a Python module, check that the running container really contains the change,
then restart and wait:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_echo src/app.py --service app --must "new_marker"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_compose_ops restart app --ready "listening on"
```

A count of zero means the container has the file but not the mark (not mounted or the edit was
not saved); a missing file gives `null`. The restart is only useful after the count is non-zero.

## 4. Known problems

- A command that returns non-zero is an answer, not an exception. Read `code` in the JSON.
- `compose_x` substitutes only values written as `$NAME` in flags passed through `args`/`--arg`;
  it does not read arbitrary shell expressions. A `$NAME` left in the command part stays literal.
- `docker_compose` runs inside the container with its paths and libraries. It is not a host
  probe with the container's addresses. Its traceback line numbers are offset by 5, and a timeout
  is `code: -1`.
- Without a ready line, `docker_compose_ops` waits only for container status (`running`/`healthy`);
  that proves the container is up, not that the application is serving.
- `docker_echo` counts matching lines, not occurrences. A missing file gives `null`, not zero.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8d54bd23
compose_x     faf7db9a
docker_compose 69c8adee
docker_compose_ops 12762db9
docker_echo   e6d5173e
docker_remote_logs 1f267e26  unverified
-->
