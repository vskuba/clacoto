# systemd — a unit's state and a journal without a human's eyes

> `systemctl status` is written for the terminal: a human will run their eyes over it, an agent
> will drown in ANSI, line wraps and "(+ )" tails. And the questions are always the same:
> is it alive, is it enabled, how much does it weigh, how many times was it reborn — and what is in
> the journal to the point. The answer lies in `systemctl show` and `journalctl`, and
> unfolds into a flat dictionary without a single regex over the status text.

## 1. A unit's state — in words, not by eye

```python
from systemd_.systemd_status import systemd_status_get

s = systemd_status_get('app.service')
# {'code': 0, 'state': 'active', 'sub': 'running', 'enabled': 'enabled',
#  'pid': 314, 'memory': 9338880, 'restarts': 0, 'description': '...', 'error': ''}
```

The taken set — `SYSTEMD_STATUS_PROPS` (`ActiveState`, `SubState`,
`UnitFileState`, `MainPID`, `MemoryCurrent`, `NRestarts`, `Description`);
`memory` — bytes, `restarts` — `NRestarts`: how many restarts of this unit
systemd remembered. `enabled` answers "is autostart on", separately
from "is it alive now" — a live-but-disabled one will die after a reboot,
and these are two different questions.

A remote node — `host=` in the `ssh_x` format, `user=True` — `--user` units.

```bash
PYTHONPATH=. python3 -m clacoto_tools.systemd_.systemd_status app.service            # JSON
PYTHONPATH=. python3 -m clacoto_tools.systemd_.systemd_status app.service --host node
```

## 2. The journal: a tail with a filter, without `grep` over outputs

```python
from systemd_.systemd_journal import systemd_journal_tail

j = systemd_journal_tail('app.service', lines=50, since='-10 min', grep='error')
# {'code': 0, 'lines': [...], 'error': ''}
```

`grep` filters **locally**, case-insensitively, while `SYSTEMD_JOURNAL_SCAN` (5000) lines are
dumped — otherwise a filter over 50 lines would find what happened to get into the window, and
the lie "the journal is clean" is worse than no answer.
There is no `-f` deliberately: a hanging tail in an agent's tool is a hanging
process.

```bash
PYTHONPATH=. python3 -m clacoto_tools.systemd_.systemd_journal app.service -n 20 --since '1 hour ago' --grep timeout
```

### A process's journal when there is no unit name

Someone else's daemon is called anything, and sometimes — is even started by hand; but the number
of the process listening on a port is always visible. `pid=` narrows the selection by the `_PID`
field of journald, and you can ask this way **instead of** a unit or together with it:

```python
j = systemd_journal_tail(pid=1273249, grep='token=')          # whose unit it is — does not matter
j = systemd_journal_tail('app.service', pid=1273249)          # this process inside the unit
```

Without either, the answer is `code` = -1 and `error`: an empty list here would read
as "the journal is clean", while in fact it was not said whose journal is needed.

⚠ But the kernel hands out process numbers in a circle, and the journal remembers them all: a selection by
`pid` without `since` brings lines from the previous life of the same number too.

```bash
PYTHONPATH=. python3 -m clacoto_tools.systemd_.systemd_journal --pid 1273249 -n 5
```

## Pitfalls

1. **A frozen unit looks alive**: `SIGSTOP` (or `docker pause` from above) leaves
   `active (running)`, the port open (the kernel's accept-queue) and the memory in `MemoryCurrent`.
   The sign of freezing — `T` in `/proc/<pid>/stat`, and you must ask it separately; this module does not
   give it.
2. **`MemoryCurrent` without a control group is an enormous number**, not zero:
   switched-off accounting gives `18446744073709551615`; the module folds it into `None`, while a naive
   call of `systemctl show` sums this into a report about "petabytes".
3. **`--since` understands relative times** (`'-10 min'`, `'1 hour ago'`) — no need to twist
   with `date`, but it takes the time zone local: a journal with a UTC machine and local
   time can drift apart.
4. **The journal without `-u` of a unit living under another user is not readable by
   just any member of `adm`**: a `code 1` with a "no permissions" right — that is not
   "there are no lines", and telling them apart is the caller's business, not this module's.
5. **The `grep` filter knows nothing about meaning**: does `error` not find `Error:` inside a
   JSON string? — it will find, it is a substring; but "error level" it will not find.
   Fine selection is beyond the adjustment's reach.
