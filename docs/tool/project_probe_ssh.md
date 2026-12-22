# Project probe SSH — domain code inside the production container

> `project_probe_ssh` runs a piece of domain code inside a container on an SSH host; its twin
> `project_probe` runs the same code on the development host with the panel's environment and
> reachable addresses. Both answer stdout; a non-zero exit is a `RuntimeError` with the stderr tail
> (`project_probe_ssh` falls back to the stdout tail when stderr is empty).

Search: domain code inside the prod container, run on that machine with the panel environment, prod probe from the outside, domain code outside the container

## 1. What it is for

Use these probes to check a live import, a registry, or a function signature, not to run a job or
change data. Pick the target by the question:

| Tool | Where it runs | Use when |
|------|---------------|----------|
| `project_probe` | the development host, outside the container, with address substitution | the local stack's config, database, or import is the question |
| `project_probe_ssh` | a container on the named SSH host | the production image, registries, or live stack composition is the question |

For the environment of a local raised container, use `docker_compose_python` from the universal
`docker_` tools instead. The order is: choose the target, pass a coroutine body with `-a`, read
stdout.

## 2. Commands

```bash
python -m clacoto.project.project_probe -a '<coroutine body>' [--service uvicorn] [--root DIR]
python -m clacoto.project.project_probe_ssh -a '<coroutine body>' --target <ssh alias>
    [--container uvicorn]
```

- `-a`/`--async-code` is required and is a coroutine body: `await` works at the top level, and the
  tool adds the `async def` wrapper and `asyncio.run` itself.
- `project_probe` takes `--service` (default `uvicorn`) and `--root`; `project_probe_ssh` takes
  `--target` (an SSH alias) and `--container` (default `uvicorn`).
- The container is first looked up by exact name with `docker inspect`; if there is no exact match,
  the first raised container whose name contains the substring is used.
- `project_probe_ssh` sends the code through stdin, not as a command-line argument, so quotes arrive
  whole; `project_probe` passes it with `-c`. Inside the container the interpreter is `python`, then
  `python3`.

## 3. How it works

The module is `src/clacoto/project/project_probe_ssh.py`. `project_probe` builds the environment
of the project panel on the development host, substitutes
the declared host addresses for the ones reachable from the host, and runs the body in the project
interpreter. `project_probe_ssh` copies the body to the target, chooses the container, and runs it
inside the container with the live environment. A container exit code that is not zero raises a
`RuntimeError`; the message carries the tail of stderr (or of stdout when stderr is empty). An SSH
failure is reported as an error, not as empty output.

When the body contains `await `, both tools wrap it in the same coroutine shape, which adds four
lines before the body. A traceback line number is then the body line plus four.

## 4. Worked example

Local import and configuration check:

```bash
python -m clacoto.project.project_probe -a \
  'from app.site_setting import SITE_KNOWN as S; print(len(S))'
```

The same check against the production container:

```bash
python -m clacoto.project.project_probe_ssh \
  -a 'from app.site_setting import SITE_KNOWN as S; print(len(S))' \
  --target example-prod --container uvicorn
```

A body that awaits a repository call:

```bash
python -m clacoto.project.project_probe_ssh \
  -a 'from app.orders import load; print(await load(7))' \
  --target example-prod
```

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `the code exited with N` | The code raised inside the container; read the tail in the error (stderr, or stdout when stderr is empty). |
| The container is not found | Check the exact name; a substring match can pick another raised container. Pass `--container` with a narrower name. |
| The line number in a traceback looks shifted | When the body contains `await `, the coroutine wrapper adds four lines. Subtract four to find the body line. |
| Quotes are mangled | The code must be passed as one `-a` argument; the tool sends it through stdin, so avoid shell interpolation by single-quoting the body. |
| The probe sees the wrong host addresses | `project_probe` substitutes the host-reachable addresses; for the container's own network use `project_probe_ssh` or `docker_compose_python`. |
| The probe changes data | These tools run live code. Do not call writers, queue consumers, or migrations from a probe; check the import or the read path. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          38342c87
project_probe 9235b76a
project_probe_ssh e9ef4583
-->
