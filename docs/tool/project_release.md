# Project release — the task ladder from branch to production

> `project_release` walks one task across every touched service through the same seven rungs:
> branch → PR → checks → merge → tag → deploy → verify. A run without `--apply` changes nothing;
> `--until` stops at a named rung; production deploy needs `--yes-prod`.

Search: release flow of a task step by step, branch pr merge tag deploy verify, the path from worktree to production

## 1. What it is for

Use it after the task's commits are on a feature branch in each service repository. The git and
GitHub rungs are shared and wrapped in a replaceable `GithubOps`; the project declares a
`ReleaseFlow` subclass in `.clacoto/tools/clacoto_/clacoto_release.py` through
`clacoto_release_flow()`. The flow names the `ServiceRegistry`, `EnvRegistry`, the PR base branch,
`branch_fmt`, `tag_prefix`, `next_tag` (the tag rule; default semantic version with a patch bump),
`default_env`, `deploy_state`/`verify_state` for idempotency, and the repository root. Its
`prod_deploy_requires_confirm` defaults to `True`.

The order is: `plan` → `status` → `run` without `--apply` → `run --apply` up to the rung you want.

## 2. Commands

```bash
python -m clacoto.project.project_release plan <task> [--env ENV] [--services a,b] [--root DIR]
python -m clacoto.project.project_release status <task> [--env ENV] [--services a,b] [--root DIR]
python -m clacoto.project.project_release run <task> [--until STEP] [--env ENV]
    [--services a,b] [--apply] [--yes-prod] [--root DIR]
```

- `task` is the task key; `branch_fmt` turns it into the branch name.
- `--until` is one of `branch`, `pr`, `checks`, `merge`, `tag`, `deploy`, `verify`; empty runs all.
- `--env` selects the deploy/verify environment; empty uses the flow's `default_env`.
- `--services` is a comma-separated list; by default the services with a task branch on origin, or
  all services from the registry when none has one.
- `--apply` executes; without it the command only prints the plan. `--yes-prod` confirms a deploy
  into an environment the registry marks as production.

Exit codes: `0` — the plan or run completed; `1` — a flow value error or a failed outward step;
`2` — no flow declaration, or the project has not implemented `deploy`/`verify`.

## 3. How it works

Every rung is idempotent: `status` checks whether the branch is on origin, the PR is open or
merged, the checks are green, the merge is reachable from the base, the tag is on the base head,
and the flow's `deploy_state`/`verify_state` reports the environment. A repeat skips the finished
rungs. A branch deleted after its merge counts as finished up to `merge`: its PR says `merged`, so
a repeat creates neither the branch nor the PR again. The two project-owned rungs are the
exception the flow itself controls: with the default `deploy_state`, which reports nothing, a
repeat run up to `deploy` deploys again — override the state method if a re-deploy must be
skipped. Every executed step leaves a trace in runs through `project_run_artifact`.

The production guard runs before the first outward step, not halfway up the ladder. A run without
`--apply` still asks for the flow and prints the planned steps, but sends nothing. The default tag
rule is semantic-version with a patch bump and the flow's `tag_prefix`.

## 4. Worked example

```bash
python -m clacoto.project.project_release plan TASK-42
python -m clacoto.project.project_release status TASK-42 --env stage
python -m clacoto.project.project_release run TASK-42 --until merge --apply
python -m clacoto.project.project_release run TASK-42 --until deploy --env stage --apply
python -m clacoto.project.project_release run TASK-42 --until deploy --env prod --apply --yes-prod
```

The first run stops at `merge`; the second deploys the merged line to staging; the last one is the
explicit production confirmation.

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `there is no flow` | Add `clacoto_release_flow()` in `.clacoto/tools/clacoto_/clacoto_release.py`; `cct init` lays a commented example. |
| `there is no step ...` | `--until` must be one of the seven rungs, spelled exactly. |
| A run changed nothing | `--apply` was omitted. A dry run is the default. |
| Production deploy refused | Pass `--yes-prod`, and only after the staging deploy and verify are green. |
| `not implemented` for deploy or verify | The flow did not override those steps; the shared module cannot know the project's deployment. |
| A service is missing from the plan | No task branch exists and it was not named in `--services`; name it explicitly or create its branch. |
| `gh` authentication fails | The GitHub rungs use `gh` in the service repository; authenticate it there first. |
| A tag is not found | The tag rule or prefix differs; check the flow's `tag_prefix` and `next_tag`. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9fde66bd
project_release 6fc77796
-->
