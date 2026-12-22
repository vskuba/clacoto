# The panel's edit cycle: restart, health, query — in this order

> An edit of a template or of Python is visible to the container only after a restart (Jinja
> caches templates in the process). `uvicorn_dev_up()` raises the shift's service
> (restart of a live one, up — of a dead one) and waits for `/health`, not a `sleep 3`: readiness
> is measured by the panel's answer, not by a stopwatch. The tool is
> `clacoto_tools/uvicorn_/uvicorn_dev.py`,
> the CLI: `python3 -m clacoto_tools.uvicorn_.uvicorn_dev up|health`.

## 1. Readiness is an answer, not a timer

A start with migrations is longer than three seconds, and a first query into a not-yet-raised
uvicorn is not a test but noise: a `sleep 3` does not always guess, and the agent decides that
the panel fell. `uvicorn_dev_health()` polls `/health` up to the `timeout` and
gives a literate error of what the unhealthiness ended with.

## 2. The cycle: pointer → restart → client → suite

1. `python3 -m clacoto.project.project_submodule state` — the panel spins on the same
   line as the edit (see `docs/tool/project_submodule.md`); otherwise everything below
   checks an old version.
2. an edit → `python3 -m clacoto_tools.uvicorn_.uvicorn_dev up` — a restart and the health.
3. `python3 -m clacoto_tools.uvicorn_.uvicorn_panel GET /api/...` — an answer under an account.
4. the suite — `project_test` (see `docs/tool/project_test.md`), not with curl.

## Pitfalls

- **compose remembers the project from the directory**: a restart from a worktree without the main
  deployment in cwd gives "service is not running" — the module calls compose from
  `project_main_root()`, by hand this is forgotten.
- **`--reload` uvicorn is not a replacement**: a worker has its own shift, and a reload would drop the shift's
  rounds on every letter; which is why a restart is a regular step of the cycle, not an accident.
