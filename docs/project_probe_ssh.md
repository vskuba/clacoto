# Project probe ssh — domain code inside the prod container

> `src/clacoto/project_/project_probe_ssh.py`: a piece of code is executed by a container raised
> on that host — its `PYTHONPATH`, its `.env`, the service names from the internal
> network. The answer — stdout; a foreign exit code — a `RuntimeError` with the tail of stderr.

    PYTHONPATH=.clacoto/core python3 src/clacoto/project_/project_probe_ssh.py \
        -a "from src.dating.site_setting import SITE_KNOWN as S; print(len(S))" \
        --target rhapsody-prod --container uvicorn

## 1. Why

To check that the code on prod **is there and is built as intended**, by eyes over a diff
is not possible: the rollout goes as an archive, there is no repository on the machine, and the question "did the setting
registry assemble at all with the new key?" — this is a question not to the files, but to the
**live import**. Exactly this way in battle the lines were born of

```bash
ssh host 'cd ~/app && docker exec container python -c "from x import y; print(...)"'
```

with a doubled eating of quotes (shell → the container's sh) and no way of multi-line
code. `project_probe` — a twin of the trick, but it executes the code **on the
developer's host** with address substitution; to a foreign machine it has no road.

## 2. The device

Three ways to run the domain code, and confusing them is expensive:

| With what | Where it runs | When |
|-----|-----------------|-------|
| `project_probe` | the development host, addresses outward | logic, DB, the config of the local stack |
| `docker_compose_python` | the container of the **local** compose | the same, but the environment of a raised service |
| `project_probe_ssh` | the container **on that host** | registries, imports, the composition of the live stack's functions |

The code arrives through stdin (`printf %s "$CLACOTO_CODE" > tmp`), not as an argument:
quotes of any sort arrive whole. The container is searched in two steps — an exact name
via `docker inspect`, otherwise a substring among the raised ones (`uvicorn` will find
`dating_uvicorn`). The interpreter is chosen inside the container: `python`, if not —
`python3`, images on slim-without-`python` do not break this.

A body with `await` is wrapped into a coroutine by the same rule as `project_probe`'s.

## Pitfalls

⚠ **The line numbering in the traceback shifts by 4** — the size of the `asyncio`
wrapper's header. The shift is constant: the piece's line + 4.

⚠ **One must look at the exit code of the container, not ssh**: the script finishes with
the process's code, so a `Traceback` inside — this is a `RuntimeError` here, not a
silent empty stdout.

⚠ **The container name — a substring**, the **first** match is taken: on a stand with
two panels `uvicorn` will land on the one raised earlier. An exact name always
wins (`docker inspect` is asked first).

⚠ **This is not a check of the work, it is a check of the code.** The handles and the rounds are not called
from here — the database and the queue are live; only the import, the registry, the signature.
