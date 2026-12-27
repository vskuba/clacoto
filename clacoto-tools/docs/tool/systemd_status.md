# systemd — a unit's state and a journal without a human's eyes

> Read a unit's state, enabled flag, memory, restarts, and a filtered journal from `systemctl show` and `journalctl` instead of parsing terminal text.

Search: systemd unit state as json, unit enabled and active, journal tail with local grep, journal by pid when no unit, install a systemd user unit

## 1. What it is for

`systemctl status` is written for a terminal: ANSI, line wraps, and decoration. The questions are
always the same: is it alive, is it enabled, how much memory does it use, how many times did it
restart, and what is in the journal up to the point. The answer lies in `systemctl show` and
`journalctl`, returned as a flat dictionary without regex over status text.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.systemd_.systemd_status app.service
PYTHONPATH=clacoto-tools python -m clacoto_tools.systemd_.systemd_status app.service --host node
PYTHONPATH=clacoto-tools python -m clacoto_tools.systemd_.systemd_journal app.service -n 20 --since '1 hour ago' --grep timeout
PYTHONPATH=clacoto-tools python -m clacoto_tools.systemd_.systemd_journal --pid 1273249 -n 5
```

`systemd_status` takes `--host`, `--user`, and `--timeout`. `systemd_journal` takes `--pid`,
`-n`, `--since`, `-g`, `--host`, `--user`, and `--timeout`.

## 3. A unit's state — in words, not by eye

```python
from clacoto_tools.systemd_.systemd_status import systemd_status_get

s = systemd_status_get('app.service')
# {'code': 0, 'state': 'active', 'sub': 'running', 'enabled': 'enabled',
#  'pid': 314, 'memory': 9338880, 'restarts': 0, 'description': '...', 'error': ''}
```

The property set is `SYSTEMD_STATUS_PROPS`: `ActiveState`, `SubState`, `UnitFileState`, `MainPID`,
`MemoryCurrent`, `NRestarts`, and `Description`. `memory` is bytes; `restarts` is `NRestarts`.
`enabled` answers whether autostart is on, separately from whether the unit is alive now: a
live-but-disabled unit dies after a reboot.

A remote node uses `host=` in the `ssh_x` format; `--user` selects user units.

`systemd_status_units_get(units, user=True, timeout=5.0, runner=...)` answers several units in
ONE `systemctl show` call. Each row carries `{code, state, sub, load, since, error}`, where
`since` is the unix second of the last state change (read from `StateChangeTimestamp` with
`--timestamp=unix`, or the active/inactive enter timestamp as a fallback) or `None`. A missing
systemctl, a failed command or a timeout returns every unit as `unknown` without raising; the
`runner` argument lets tests record the one call instead of running systemctl.

## 4. The journal: a tail with a filter, without grep over outputs

```python
from clacoto_tools.systemd_.systemd_journal import systemd_journal_tail

j = systemd_journal_tail('app.service', lines=50, since='-10 min', grep='error')
# {'code': 0, 'lines': [...], 'error': ''}
```

`grep` filters locally and case-insensitively, while `SYSTEMD_JOURNAL_SCAN` (5000) lines are
dumped. Filtering only the requested 50 lines would report "the journal is clean" when the match
is just outside the window. There is no `-f`: a hanging tail in an agent's tool is a hanging
process.

### 4.1 A process's journal when there is no unit name

Someone else's daemon can be called anything or started by hand, but the pid listening on a port
is visible. `pid=` narrows by the `_PID` field of journald, either instead of a unit or together
with it.

```python
j = systemd_journal_tail(pid=1273249, grep='token=')
j = systemd_journal_tail('app.service', pid=1273249)
```

Without either a unit or a pid, the answer is `code: -1` and an error. An empty list would read as
"the journal is clean" when it was never said whose journal is needed. A pid without `since` can
bring lines from the previous life of the same number.

## 5. Unit installation

`systemd_unit` owns these helpers: `systemd_unit_render` fills the template's `@EXEC_START@`
token with the `ExecStart` the caller supplies — typically a console script beside the
interpreter from `systemd_unit_exec_start`.
`systemd_unit_install` backs up a differing previous unit with a timestamp, writes the new text,
then runs `daemon-reload` and `enable --now`. `enable=False` leaves only the reload, for a service
unit whose timer owns autostart. `systemd_service` is the public idempotent seam: an identical unit
is left byte-identical, but `systemctl` still runs so the service is enabled.

The caller owns the template text, file name, and service name. A dry run writes nothing and runs
nothing.

## 6. Worked example

Check the unit, then read its last error lines:

```python
from clacoto_tools.systemd_.systemd_journal import systemd_journal_tail
from clacoto_tools.systemd_.systemd_status import systemd_status_get

state = systemd_status_get('app.service')
journal = systemd_journal_tail('app.service', lines=50, since='-30 min', grep='error')
print(state['state'], state['enabled'], state['restarts'])
print(journal['lines'])
```

If the unit is active but the service is not answering, check whether the process is frozen:
`SIGSTOP` leaves `active (running)` and the port open. The sign is `T` in `/proc/<pid>/stat`,
asked separately; this module does not give it.

## 7. Pitfalls

- A frozen unit looks alive. `SIGSTOP` or a container pause leaves `active (running)`, the port
  open, and memory counted.
- `MemoryCurrent` without a control group is an enormous number, not zero. Disabled accounting
  gives `18446744073709551615`; the module folds it to `None`.
- `--since` understands relative times such as `-10 min` or `1 hour ago`, but uses the local time
  zone. A journal from a UTC machine can drift.
- A unit under another user is not readable by every member of `adm`. A `code 1` with a
  permission error is not "no lines"; telling them apart is the caller's business.
- `grep` is a substring, not a level filter. `error` finds `Error:` inside a JSON string but does
  not mean "error level".

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3606d374
systemd_journal 8f8c363d
systemd_service d423fc02
systemd_status b59d960a
systemd_unit  27ffce91
-->
