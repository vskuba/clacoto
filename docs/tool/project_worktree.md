# Project worktree — raise a task server over a copy and run its suite

> `project_worktree` raises a task server over a task directory, waits for health, and its `test`
> command raises a one-off server over the copy and runs tests against it. The one-off server gets
> its own container and loopback port, so parallel copies do not disturb each other or the common
> task server.

Search: raise task worktree panel, task server over a worktree, php suites on a copy, worktree test run

## 1. What it is for

Use it when a git worktree or task copy needs its own running application: a feature branch, a
parallel agent, or a PHP project with a suite that needs a live stack. `up` raises the server and
prints its base URL; `test` raises a temporary server, runs pytest or a PHP suite, and cleans up;
`down` stops the task service.

The order is: `up` (or `test` directly) → run the checks → `down` before deleting the worktree.

## 2. Commands

```bash
python -m clacoto.project.project_worktree up [dir] [--worktree DIR]
    [--service uvicorn_task] [--timeout 120]
python -m clacoto.project.project_worktree down [--service uvicorn_task]
python -m clacoto.project.project_worktree test [targets...] [--worktree DIR]
    [--service uvicorn_task] [-k FILTER] [--timeout 120]
python -m clacoto.project.project_worktree test <main checkout> --suite phpunit|behat|phpcs|psalm
    [--filter VALUE] [--path PATH] [--timeout 3600]
```

- `up` takes the task directory as a positional argument or `--worktree`; with neither it uses the
  current directory. It prints the base URL after the health check.
- `down` stops and removes the named compose service. It finds the main checkout from cwd.
- `test` defaults to `tests/`; `-k` adds a pytest filter. The temporary server is removed whatever
  the test outcome.
- `--suite` switches to a PHP suite over the copy. The positional argument is the **main checkout**
  of the repository, not the test target. `--filter` maps to phpunit's `--filter` or behat's
  `--name`; `--path` selects the feature or suite path for phpunit or behat.

## 3. How it works

The `test` path finds the main checkout above the worktree, reads the service from the main
checkout's `docker compose config`, and starts a container from the same image, network, variables,
and command, but with the worktree mounted instead of `/app`. The container gets its own name and a
free loopback port. `test` points `BASE_URL` at that port and runs pytest from the host with the
main checkout's `.venv`; the container is removed in a `finally` block. `up` instead raises or
restarts the named compose service over the worktree and returns its published URL.

The `.env`, `.env.local`, `.venv`, and legacy layer links are shared from the main checkout into the
worktree. For the one-off `test` container, secrets go in as a `0600` file, not as command-line
arguments. The database is shared with the main stand, so tests must create and clean their own data.

## 4. Worked example

```bash
git worktree add ../task-42 feature/task-42
cd ../task-42
python -m clacoto.project.project_worktree up --service uvicorn_task
# the printed base URL is the server for this copy
python -m clacoto.project.project_worktree test tests/test_orders.py -k accept
python -m clacoto.project.project_worktree down --service uvicorn_task
```

For a PHP suite, run from the worktree and name the main checkout:

```bash
python -m clacoto.project.project_worktree test ../main-checkout --suite phpunit --path tests/Unit
```

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `there is no service ... in the compose` | `--service` must match a service in the main checkout's compose file. |
| `docker run` says the image does not exist | The service is described only by `build:`; build it in the main checkout first. |
| The server never becomes healthy | The timeout expired and the error carries the container's last log lines; read them, then raise `--timeout`. |
| Tests see the main stand's data | The database is shared by design; tests must clean up. The server copy is isolated, the data is not. |
| A worktree directory is deleted while the service runs | Run `down` first; otherwise the container keeps pointing at a missing directory. |
| `--suite` runs the wrong thing | The positional argument is the main checkout; the suite and path are selected by `--suite` and `--path`. |
| A service described only by `build:` has no image | Compose does not fill the default image name in `config`; build the image in the main checkout. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          b36f4dc2
project_worktree 083998bb
-->
