# systemd_service — one service record, its unit and timer, and its health

> A service is declared once as a frozen `ServiceRecord`; the unit and timer are rendered from it, installed without touching an unchanged file, and the release reads the same record.

Search: service record systemd unit, render service unit from record, install service timer from record, service health check address, discover clacoto.services records

## 1. What it is for

The systemd tools in `systemd_` install a unit from text the caller prepared. This page is the
service record that supplies that text: `ServiceRecord` holds the name, description, console
script command, port, health path, restart policy, wait, schedule and environment of one service.
`systemd_service_record` renders the user unit and timer, installs or refreshes them, builds the
command for a check on another port, asks the health address, and discovers the records of
installed packages.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -c "from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_discover; print([r.name for r in systemd_service_record_discover()['records']])"
PYTHONPATH=clacoto-tools python -c "from clacoto_tools.systemd_.systemd_service_record import ServiceRecord, systemd_service_record_unit; r = ServiceRecord(name='clacoto-demo', description='Demo', command='clacoto-demo-server serve', port=18998, health='/health'); print(systemd_service_record_unit(r, '/path/to/venvs/current'))"
```

The functions are called from Python; there is no command-line parser in this module.

## 3. The record and the rendered unit

```python
from clacoto_tools.systemd_.systemd_service_record import (
    ServiceRecord, systemd_service_record_command_check,
    systemd_service_record_health_ask, systemd_service_record_install,
    systemd_service_record_render,
)

record = ServiceRecord(
    name='clacoto-demo',
    description='Demo service',
    command='clacoto-demo-server serve',
    port=18998,
    health='/health',
    may_restart=True,
    wait_s=2,
    schedule='',
    env={'CLACOTO_DEMO_ROOT': '%h'},
)
parts = systemd_service_record_render(record, '/path/to/venvs/current')
report = systemd_service_record_install(record, '/path/to/venvs/current')
answer = systemd_service_record_health_ask(record)
check = systemd_service_record_command_check(record, '/path/to/venvs/current', 18999)
```

`health` is `/health` for every ported service. `command` is the console script name and its
arguments, never an interpreter path and never the port: the renderer starts the script beside the runtime environment's `bin/python` and adds
`--port <port>` when the record has a port. `schedule` renders a timer with `OnCalendar` and
`Persistent=true`, or, for an interval, `OnActiveSec` and `OnUnitActiveSec` without
`Persistent=true`; an empty schedule keeps the service running with `Restart=on-failure`,
`RestartSec=<wait_s>` and `StartLimitIntervalSec=0`. `may_restart` is release policy, not a unit
directive. So are `replaces`, the older units (`name.service`, `name.timer`) the release stops, disables
and removes before the new one starts, and `after_release`, one command for a person that the release
prints and never runs. Validation at construction names the service and the field in every error.

`systemd_service_record_install` compares the rendered text with the installed files first. An
unchanged unit and timer cause no write, no backup and no `systemctl` call; a changed unit is backed
up with a stamp and rewritten, then `daemon-reload` runs and the service (or the timer) is enabled.
A scheduled record installs its service unit with `enable=False` so the timer owns autostart; when
the timer changes, the timer is enabled, not the service. A dry run writes nothing and runs
nothing. The install function never restarts a running service; after it returns, the release
tool restarts each service it changed or updated when `may_restart` allows that.
`systemd_service_record_command_check` starts the same command on another port;
`systemd_service_record_health_ask` returns `{ok, status, url, reason, body, json}` and treats any
status other than 200 or a timeout as a failure with the reason. The health contract is 200 with
`{"service", "version"}`. `systemd_service_record_discover` reads only the `clacoto.services`
entry-point group, spelled `<package>.service_.service:SERVICES` as a list of records, and returns
`{records, errors}`; an error carries `{package, reason}` for the caller to decide. Passing
`with_owners=True` adds `owners`, the same records grouped by the owning distribution name.

The release tool reads the declarations with:

```python
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord, systemd_service_record_discover
```

## 4. Known problems

- `ExecStart` is built from the stable `.../venvs/current/bin/python` address passed as
  `runtime_dir`; passing a versioned plugin cache directory gives a unit that breaks on update.
  The record does not resolve the active generation itself.
- A scheduled service unit is installed with `enable=False` so the timer owns autostart. If the
  timer is removed from the record, refresh backs up and removes the old timer file.
- The unit text is canonical: fields the record does not have (`Nice`, `After`,
  `Documentation`, `AccuracySec` other than the default) are not emitted. Keep such a unit out of
  this pattern or move the setting into the record first.
- Discovery reports a broken package in `errors` rather than skipping it; a caller that ignores
  `errors` can still treat a missing service as healthy. Check both keys.
- Health is asked over plain HTTP on `127.0.0.1` by default; a service bound to another host or
  speaking HTTPS needs the explicit `host`/`port` arguments or an injected opener. Every ported
  service answers `/health` with 200 and `{"service", "version"}`, and the live rule compares the
  version with the one installed in the runtime environment.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          adaa65c7
systemd_service_record 188f5499
-->
