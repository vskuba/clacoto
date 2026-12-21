# The port as a subject: is it free, and wait until it is taken

> "I started the service" and "the service is ready" are different claims, and
> the second is always about the port. You cannot eyeball a port, and nobody
> writes a `while ! nc -z` loop in every script purely out of laziness. A single
> TCP-connect poke every half second answers the question more precisely than
> `ss` without privileges.

## 1. Right now

```python
from net_.net_port import net_port_free

net_port_free(8790)            # False — someone is accepting
net_port_free(54321)           # True  — nothing to connect to
```

## 2. When it happens

```python
from net_.net_port import net_port_wait

net_port_wait(8080, timeout=30)          # wait until taken: True/False
net_port_wait(8080, up=False)            # wait until freed (restart)
```

Returns a **flag**, not an exception: not waiting long enough is an ordinary
answer from the watchman.

```bash
PYTHONPATH=. python3 -m clacoto_tools.net_.net_port free 8790          # rc 0 — free, 1 — taken
PYTHONPATH=. python3 -m clacoto_tools.net_.net_port wait 8080 --timeout 60
PYTHONPATH=. python3 -m clacoto_tools.net_.net_port wait 8080 --down   # wait until it goes dark
```

## Pitfalls

1. **`up` means "someone accepts TCP", not "the service is healthy"**: a process
   halfway to readiness (model warm-up, DB migration) already holds the port —
   health is checked through your own explicit signal (`/health`).
2. **Free ≠ unreachable for everyone**: `net_port_free` looks from the given
   `host` (loopback by default). A port firewalled off from the outside looks
   occupied from loopback only if something local holds it — look from the side
   the traffic will come from.
3. **A hanging listener** (accepts but never finishes the response) — the
   connect poke hangs until the timeout and counts as... a connection: the port
   is taken. That is correct, but it explains why `free` can take a whole
   second where you expect an instant answer.
4. **A port taken by a foreign process is also "cannot be free"**, but the
   module deliberately does not name the owner: `ss -tlnp` requires privileges
   and parsing, and the decision "port taken, by whom" is usually made by a
   human.
