# Docker Compose — run a command or Python in a service, restart with readiness, read the log

> Work inside the compose stack from the project root: substitute env values into arguments, run Python with the service interpreter, confirm a restart, and count whether the container sees an edit.

Search: run command inside compose service, python code with service interpreter, restart compose service and wait, container sees my edit, compose logs since edit

## 1. What it is for

Four modules cover the edit-and-check loop. `compose_x` runs a command in a service container, substitutes `$NAME` values in flags passed
through `args` or `--arg` from the project environment, and returns the exit code. `docker_compose` sends Python code to the service interpreter, adds `asyncio.run` and prints
the return value as JSON. `docker_compose_ops` restarts a service and waits for readiness, or
reads journal lines by pattern. `docker_echo` counts how many times an edit mark is visible in a
file inside the container.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.compose_x app_mysql -- mysql --default-character-set=utf8mb4 -e "SELECT 1"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_compose app "from app.db import ping; return await ping()"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_compose_ops restart app --ready "listening on"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_compose_ops logs app --grep "ERROR" --since "5 min ago"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_echo src/app.py --service app --must "new_marker"
```

`compose_x` returns the command's exit code in its JSON answer. Flags passed with `--arg` are
inserted before the command; a `$NAME` value is taken from the environment. Flags in the command
part are passed as written. `docker_compose` accepts `-` as the code and reads stdin.
`docker_compose_ops restart` waits by a ready line or the container status, never by a fixed
sleep.

## 3. Worked example

After editing a Python module, check that the running container really contains the change,
then restart and wait:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_echo src/app.py --service app --must "new_marker"
PYTHONPATH=clacoto-tools python -m clacoto_tools.docker_.docker_compose_ops restart app --ready "listening on"
```

A count of zero means the file is not mounted into the container or the edit was not saved.
The restart is only useful after the count is non-zero.

## 4. Known problems

- A command that returns non-zero is an answer, not an exception. Read `code` in the JSON.
- `compose_x` substitutes only values written as `$NAME` in flags passed through `args`/`--arg`;
  it does not read arbitrary shell expressions. A `$NAME` left in the command part stays literal.
- `docker_compose` runs inside the container with its paths and libraries. It is not a host
  probe with the container's addresses.
- A restart without a readiness condition proves nothing. `docker_compose_ops` refuses to guess.
- `docker_echo` counts marks in a file. A zero count can also mean the path is wrong inside the
  container.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b89280e5
compose_x     faf7db9a  unverified
docker_compose 69c8adee  unverified
docker_compose_ops 12762db9  unverified
docker_echo   870aaa1e  unverified
-->
