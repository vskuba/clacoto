# Project doctor — one command to check keys, hosts, databases, and files

> `project_doctor` runs the project's declared checks plus two shared layout checks. Each line is
> `✅`, `❌`, or `➖`; the exit code is `1` when any check fails, `0` when all pass, and `2` when
> there is nothing to check.

Search: project doctor before a release, are keys hosts and databases alive, one command health check of the project

## 1. What it is for

Use the doctor before a release or after changing a registry, a key, or a host. It answers whether
the declared accesses are alive, not whether the application is correct. The checks come from
`.clacoto/tools/clacoto_/clacoto_doctor.py` (`clacoto_doctor_checks(env=...)`) or, when that file
has no `clacoto_doctor_checks` function, from the environment registry. The doctor also always adds the tool-shadowing check
and the `.clacoto/.env` machine-file check.

The order is: declare the checks, run the doctor, then fix the `❌` lines before deploying.

## 2. Commands

```bash
python -m clacoto.project.project_doctor [--env ENV] [--only SUBSTRING] [--root DIR]
```

- `--env` filters the shared checks and is passed to the declaration.
- `--only` runs only checks whose name or group contains the substring, case-insensitive.
- `--root` selects another project root.

Exit codes: `0` — no failed check (optional `➖` does not fail); `1` — at least one `❌`; `2` —
neither a doctor declaration nor an environment registry is present.

## 3. How it works

The check factories are `project_doctor_key`, `project_doctor_host`, `project_doctor_database`,
`project_doctor_command`, and `project_doctor_file`. `project_doctor_host` resolves the host and,
with `port=`, also checks a TCP connect; `project_doctor_database` runs `select 1` through
`project.project_db`; `project_doctor_command` checks a command in `PATH`; `project_doctor_file`
checks that a file exists. A check returns `(ok, detail)`; `ok` may be `None` for an optional thing
that is not done. An exception inside a check becomes a `❌` with the exception class in the
detail. A `hint` is printed only under a non-`✅` line; key values never appear in the report —
only key names, hosts, and failure reasons. `project_doctor_text` groups the lines and ends with
`summary: N ok, M fail` (plus `, K optional` when any are optional); `project_doctor_rc` only looks
at `ok is False`.

The shared checks resolve hosts from the environment registry and require the MySQL key names when
the registry declares databases. They also carry `Semantic search` (`project_doctor_semantic_search`,
shared with the setup checklist): ✅ `ready` when the encoder's libraries and model are on the
machine, ➖ `missing: …` when a part is not — search by words still works, so it never fails the
run. The machine-file check looks at `.clacoto/.env`: it must exist, be
closed to group and others (the template is `0600`), and not be tracked by git. It reports which keys are set, never their values.

## 4. Worked example

```bash
python -m clacoto.project.project_doctor --env stage
python -m clacoto.project.project_doctor --env prod --only mysql
```

A project declaration with one own check:

```python
from pathlib import Path

from clacoto.project.project_doctor import DoctorCheck, project_doctor_key
from clacoto_.clacoto_env import SHOP_ENV

def clacoto_doctor_checks(env=''):
    """The project's checks for one environment."""
    return [
        project_doctor_key(SHOP_ENV, env or 'dev', 'mysql_user'),
        DoctorCheck(
            name='upload directory',
            group='files',
            run=lambda: (Path('data/uploads').is_dir(), 'data/uploads'),
            hint='create data/uploads or fix DATA_DIR',
        ),
    ]
```

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| Exit `2`, `there are no checks` | Neither `clacoto_doctor_checks` nor an environment registry is declared. Add one; see [`project_env.md`](project_env.md). |
| `clacoto_doctor_checks` is ignored | The function name is fixed. A differently named function is not loaded; the doctor falls back to the shared checks. |
| `--only` prints only the summary | No check name or group contains the substring; the exit code is `0` because no check failed. |
| A key is `❌` but the value is in `.clacoto/.env` | The machine file is not a key file; project keys come from the main checkout's app files. See [`../guide/project_config.md`](../guide/project_config.md) §5. |
| A host check fails only from a worktree | The keys come from the main checkout; the registry is read from the project root you pass. Verify the environment's DNS/network rather than the worktree path. |
| Optional line is `➖` | The check returned `None`; it is not a failure and does not change the exit code. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9ab88706
project_doctor 2c9724cd
-->
