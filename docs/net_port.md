# The port as a subject: whether it is free and waiting until it takes

> "Raised the service" and "the service is ready" are different claims, and the second one is
> always about the port. You cannot check a port by eye, and a `while ! nc -z` loop in every
> script gets written only out of laziness. One TCP-connection attempt over half a second answers
> the question more precisely than `ss` without rights.

## 1. Now

```python
from net_.net_port import net_port_free

net_port_free(8790)            # False — someone accepts
net_port_free(54321)           # True  — there is nobody to connect to
```

## 2. When it will be

```python
from net_.net_port import net_port_wait

net_port_wait(8080, timeout=30)          # wait for it to be taken: True/False
net_port_wait(8080, up=False)            # wait for it to free up (a restart)
```

It returns a **flag**, not an exception: not waiting out is an ordinary answer of the watcher.

```bash
PYTHONPATH=. python3 -m net_.net_port free 8790          # rc 0 — free, 1 — taken
PYTHONPATH=. python3 -m net_.net_port wait 8080 --timeout 60
PYTHONPATH=. python3 -m net_.net_port wait 8080 --down   # wait until it goes out
```

## Rakes

1. **`up` means "someone accepts TCP", not "the service is healthy"**: a process
   hanging halfway to readiness (a model warm-up, a DB migration) already
   holds the port — go for health by your own manual flag (`/health`).
2. **Free ≠ unavailable to anyone**: `net_port_free` looks from the given
   `host` (the loop by default). A port the firewall closes to outsiders, from
   the loop looks taken by someone else — you must look from the side
   they will walk from.
3. **A hanging listener** (accepts but does not finish writing the answer) — the connect
   attempt hangs until the timeout and counts as... a connect: the port is taken. This
   is right, but explains why `free` can drag a whole second where
   you expect an instant answer.
4. **A port taken by someone else's process is also "cannot be free"**, but
   the module deliberately does not name the owner: `ss -tlnp` needs rights and
   parsing, and the "the port is taken, who is it" decision is usually made by a person.