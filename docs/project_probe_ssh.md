# Project probe ssh — domain code inside a prod container

> `tools/dev/project_/project_probe_ssh.py`: a piece of code is executed by a raised container
> on that host — its `PYTHONPATH`, its `.env`, the service names from the internal
> network. The answer — stdout; someone else's exit code — a `RuntimeError` with a tail of stderr.

    PYTHONPATH=.clacoto/core python3 tools/dev/project_/project_probe_ssh.py \
        -a "from src.dating.site_setting import SITE_KNOWN as S; print(len(S))" \
        --target rhapsody-prod --container uvicorn

## 1. Why

To check that the code on prod **exists and is built as intended**,
by eye over a diff is impossible: the lay-out goes by an archive, there is no repository on the machine, and the question
"did the setting registry assemble at all with the new key?" — that is a question not to files, but to
a **live import**. Exactly like that, in the field, these lines were born

```bash
ssh host 'cd ~/app && docker exec container python -c "from x import y; print(...)"'
```

with double eating of quotes (the shell → the container's sh) and the impossibility
of multiline code. `project_probe` is a twin of the trick, but executes the code **on
the developer's host** with a substitution of addresses; to someone else's machine it has no road.

## 2. How it is built

Three ways to execute domain code, and confusing them is expensive:

| With what | Where it executes | When |
|-----------|-------------------|------|
| `project_probe` | the development host, addresses outward | logic, the DB, the config of the local stack |
| `docker_compose_python` | a container of the **local** compose | the same, but with a raised service's environment |
| `project_probe_ssh` | a container **on that host** | registries, imports, the composition of the live stack's functions |

The code rides over via stdin (`printf %s "$CLACOTO_CODE" > tmp`), not as an argument:
quotes of any sort arrive whole. The container is looked for in two steps — the exact name
through `docker inspect`, otherwise a substring among the raised ones (`uvicorn` will find
`dating_uvicorn`). The interpreter is chosen inside the container: `python`, if not —
`python3`, images on slim-without-`python` are not broken by this.

A body with `await` is wrapped into a coroutine by the same rule as `project_probe`'s.

## Rakes

⚠ **The line numbering in a traceback rides by 4** — the size of the `asyncio`
wrapper's header. The shift is constant: the piece's line + 4.

⚠ **One must look at the container's exit code, not ssh's**: the script finishes
with a process's code, therefore a `Traceback` inside — that is a `RuntimeError` here, not
a silent empty stdout.

⚠ **The container's name is a substring**, the **first** match is taken: on a stand with
two panels `uvicorn` will hit the earlier raised one. An exact name always
wins (`docker inspect` is asked first).

⚠ **This is not a check of the work, this is a check of the code.** The handlers and laps are not
called from here — the database and the queue are live; only an import, a registry, a signature.