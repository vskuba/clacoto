# The port as a subject: is it free, and wait until it is taken — test availability and readiness before starting or declaring a service up

> "I started the service" and "the service is ready" are different claims, and the second is always about the port.

Search: is tcp port free, wait until port is taken, wait for service port to close, check port before start, port readiness probe

## 1. What it is for

You cannot eyeball a port, and a `while ! nc -z` loop in every script is noise. A TCP connect
probe (up to one second, repeated every 250 ms while waiting) answers the question more precisely
than `ss` without privileges. `net_port_free` asks whether someone accepts on a port;
`net_port_wait` waits until the port is taken or released.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_port free 8790
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_port wait 8080 --timeout 60
PYTHONPATH=clacoto-tools python -m clacoto_tools.net_.net_port wait 8080 --down
```

Exit code 0 means the answer is yes, 1 means no. `--host` chooses where to look from; the
default is loopback. `--step` sets the pause between attempts. `--down` waits for release.

## 3. Right now

```python
from clacoto_tools.net_.net_port import net_port_free

net_port_free(8790)     # False - someone is accepting
net_port_free(54321)    # True - nothing to connect to
```

The check is one connect attempt. A hanging listener counts as taken, because the connection
succeeds even if the response never finishes.

## 4. When it happens

```python
from clacoto_tools.net_.net_port import net_port_wait

net_port_wait(8080, timeout=30)          # wait until taken: True or False
net_port_wait(8080, up=False)            # wait until released (restart)
```

The wait returns a flag, not an exception: not waiting long enough is an ordinary answer.

## 5. Worked example

Start a service, then wait for its port before calling it ready:

```python
from clacoto_tools.net_.net_port import net_port_free, net_port_wait

assert net_port_free(8080)
start_service()
if not net_port_wait(8080, timeout=60):
    raise SystemExit('service did not take its port')
```

The port being taken is a necessary condition, not proof of health. Check an explicit health
endpoint when the service has one.

## 6. Pitfalls

- `up` means "someone accepts TCP", not "the service is healthy". A process halfway through a
  migration already holds the port.
- Free is not unreachable for everyone. `net_port_free` looks from the given host. A port
  firewalled from outside looks free from outside and occupied on loopback.
- A listener that accepts TCP makes `free` return `False` immediately; an address that drops the
  SYN (or otherwise never answers the connect) makes `free` take the full one-second timeout and
  then report `True`.
- The module deliberately does not name the owner. `ss -tlnp` needs privileges, and "port taken,
  by whom" is usually a human decision.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          1ea1d921
net_port      ce1671cb
-->
