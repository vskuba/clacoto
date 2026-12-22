# The panel's edit cycle: restart, health, query — in this order

> Restart the panel's service after an edit and wait for `/health`; readiness is an answer, not a sleep.

Search: restart panel after edit, wait for uvicorn health, panel edit cycle, does panel run my edit, stale panel process

## 1. What it is for

A template or Python edit is visible to the container only after a restart, because Jinja caches
templates and the process loaded modules at start. `uvicorn_dev_up` runs `docker compose restart`
(or `up -d` with `restart=False`) and waits for `/health`. `uvicorn_dev_health` only waits. `uvicorn_stale` checks
whether the running container started before the freshest edit, and finds `.pyc` files that
outlived their modules.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_dev up
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_dev health --timeout 30
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_stale --root /srv/project
```

`--service` selects a service name substring. `--base` sets the panel address; empty means the
module finds it. `--timeout` is the health wait in seconds.

## 3. Readiness is an answer, not a timer

A start with migrations takes longer than three seconds, and a query into a not-yet-raised
uvicorn is noise. `uvicorn_dev_health()` polls `/health` up to the timeout and gives a readable
error describing what the unhealthiness ended with. A `sleep 3` does not guess, and the agent
then decides the panel fell.

## 4. The cycle: pointer, restart, client, suite

1. Check the pointer with `python3 -m clacoto.project.project_submodule state` (see
   `docs/tool/project_submodule.md`). The panel spins on the same line as the edit; otherwise
   everything below checks an old version.
2. Edit, then run `uvicorn_dev up`: a restart and the health wait.
3. `uvicorn_panel GET /api/...`: an answer under an account.
4. Run the suite with `project_test` (see `docs/tool/project_test.md`), not `curl`.

`uvicorn_stale` answers whether a restart is needed before step 2. It compares the container's
start with changed files and lists dead `.pyc` files.

## 5. Worked example

After editing a template, restart and wait:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_dev up --service app --timeout 60
PYTHONPATH=clacoto-tools python -m clacoto_tools.uvicorn_.uvicorn_panel GET /api/health
```

The first command restarts and waits for `/health`. The second proves the panel answers under an
account. If `uvicorn_stale` said a restart is needed, do not query before the restart.

## 6. Pitfalls

- Compose remembers the project from the directory. A restart from a worktree without the main
  deployment in cwd gives "service is not running"; the module calls compose from
  `project_main_root()`.
- `--reload` is not a replacement for the cycle. A worker has its own shift, and a reload drops
  the shift's rounds on every letter. A restart is a regular step, not an accident.
- A dead `.pyc` can make an import resolve to a removed module. `uvicorn_stale` lists it; remove
  it with the owner's rights, not by guessing.
- The health endpoint proves the process answers, not that every page is intact. Use
  `uvicorn_sweep` for pages.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          292d3f17
uvicorn_dev   a4276c5c  unverified
uvicorn_stale 0e0079cc  unverified
-->
