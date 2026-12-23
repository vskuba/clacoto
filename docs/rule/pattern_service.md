# Service pattern — one record per service, the unit file and the release read it

> A service is one frozen `ServiceRecord` in the package's `service_/service.py`: its name,
> description, console script, port, health path, restart policy, wait, schedule and environment.
> The unit and timer are rendered from that record, and the release reads the same record.

Search: service record shape, one service record per service, service unit rendered from record, service port health, service timer schedule, service pattern rules

The record lives in `clacoto_tools.systemd_.systemd_service_record`. The core has no service
record; the service pattern of an add-on that ships services is a `lekalo14` description, and this
page is its description. The four live rules are held by the `lekalo14`-driven machine check
`deploy_lint --machine`. The runtime environment the unit starts from is described in
[`deploy_env.md`](deploy_env.md).

## 1. What it is for

Without one record, the same service is written twice: a hand-edited `.service` template carries
the command, the port and the restart policy, and the installer carries the same port, script and
environment again. The two drift, a pre-switch check invents a second port, and nobody can answer
which port the installed unit really uses. One record gives the unit, the timer, the check and the
release one owner.

## 2. What counts as one

A service is one `ServiceRecord` declaration. It counts when the package declares it in
`service_/service.py`; a file that declares a `ServiceRecord` elsewhere is the same kind and gets a
`service_place` finding, not a different kind. A hand-written `.service` or `.timer` template left
in the package is also matched, because it is the old shape this pattern replaces.

A timer without a service record, a script that runs once and exits, and a process started by hand
are not services of this kind. A package may declare several services; each name is declared once
and each port belongs to one service.

## 3. Where it lives

The record file is `service_/service.py` inside the package (for example
`sample_plugin/service_/service.py`). The frozen class and its tools live in
`clacoto-tools/clacoto_tools/systemd_/systemd_service_record.py`; the add-on's `lekalo14` service
pattern holds the declaration rules, and `deploy_lint --machine` holds the live rules. Installed
packages expose their records through the
`clacoto.services` entry-point group with one spelling: `<package>.service_.service:SERVICES`,
where `SERVICES` is a list of `ServiceRecord`. Discovery reads only that group; there is no
second written copy of a record. The release tool reads records with:

```python
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord, systemd_service_record_discover
```

`systemd_service_record_discover()` returns `{'records': [...], 'errors': [{'package', 'reason'}]}`;
a package whose records fail to load is in `errors`, so the release tool can decide instead of
silently skipping that service.

## 4. The shape

Every field is named in the frozen dataclass; `name`, `description` and `command` are required and
the rest have defaults. `env` is a mapping of variable name to value. `port` is `0` when
the service has no port, and then `health` is empty. With a port,
`health` is `/health`; the live rule asks it for HTTP 200. Every service with a
port answers `/health` with 200 and the JSON object `{"service", "version"}`; the live rule also
compares `version` with the version installed in the runtime environment. The version in the
answer is the version the process started with, read once at start; metadata read later through
the switched path may already name the new version while the old process still answers.

`command` is the console script name plus arguments, never an interpreter path and never the port
(the renderer adds `--port <port>`). `schedule` is a systemd calendar expression or an interval;
empty means the service keeps running. An interval timer uses `OnActiveSec` and
`OnUnitActiveSec` without `Persistent=true`; a calendar timer uses `OnCalendar` with
`Persistent=true`. A running service always gets `Restart=on-failure`,
`RestartSec=<wait_s>` and `StartLimitIntervalSec=0`. `wait_s` is only the systemd `RestartSec`
pause before a failed service is restarted; it is not the release health deadline. The release
uses one own deadline, 30 seconds by default and tuned by the profile key
`ship_service_timeout`, for both the spare-port check and the live health check.

`replaces` is a tuple of older unit names ending in `.service` or `.timer`. The release stops,
disables and removes them after the switch and before the new unit starts, because they may hold
the same port; a missing old unit is fine, and rollback restores the snapshotted units. A unit
that disappears from the release list's stored records is treated the same way and reported; a
unit no release ever wrote and no `replaces` names is never touched. `after_release` is one line of
plain text naming a step a person runs, for example a session installer command; the release
prints it as `next:` after a live release and never executes it.

`may_restart` is the release policy: the release tool restarts every changed or updated service
with it; the install function does not restart anything. A scheduled record's `may_restart`
concerns the job, not the timer: the release never starts the job itself. A changed timer is
always re-read with `systemctl --user restart <name>.timer`. A service with `may_restart=False`
that still answers from the old version after the switch is not red; the report says `still old`,
and its health answer must name either the old or the new version.

Each block below starts with its `file:` marker; together they form one repository you can copy:

```toml
# file: pyproject.toml
[project]
name = "sample-plugin"
version = "0.1.0"

[project.scripts]
sample-plugin-server = "sample_plugin.server:main"
```

```json
# file: .claude-plugin/plugin.json
{
  "name": "sample-plugin",
  "version": "0.1.0",
  "description": "A sample plugin repository.",
  "author": {"name": "Sample Author"},
  "repository": "https://example.com/sample-plugin",
  "keywords": ["sample", "plugin"],
  "dependencies": ["clacoto@clacoto"],
  "clacoto": {
    "min_api_level": 1,
    "min_base_version": "0.1.0"
  }
}
```

```python
# file: sample_plugin/__init__.py
"""The sample plugin package."""
```

```python
# file: sample_plugin/service_/service.py
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord

SERVICES = [
    ServiceRecord(
        name='sample-plugin-demo',
        description='Sample demo service',
        command='sample-plugin-server serve',
        port=18998,
        health='/health',
        may_restart=True,
        wait_s=2,
        schedule='',
        env={},
    ),
]
```

## 5. The rules

| Rule | Level | Checked | What is right | Why |
|------|-------|---------|---------------|-----|
| `service_place` | stop | add-on service pattern | the package declares records only in `service_/service.py`, each name once | two places for one declaration make the owner ambiguous |
| `service_name` | stop | add-on service pattern | the service name is the plugin name or starts with the plugin name plus a hyphen, and does not take another installed plugin's name | a unit named after another plugin is hard to find and to remove |
| `service_port` | stop | add-on service pattern | no two installed services share a port, and the number appears once in package Python | a shared port breaks the second service, and a second literal drifts |
| `service_command` | stop | add-on service pattern | the command's console script exists in the package `pyproject.toml` | a command naming an absent script fails only when the unit starts |
| `service_environment` | stop | add-on service pattern | no interpreter or environment path in the record and no hand-written unit template left | the unit must start from the one runtime environment, not a stale path |
| `service_health` | stop | add-on service pattern | a service with a port declares health path `/health` | a service without a health address cannot be checked before the switch |
| `service_unit_installed` | stop | `deploy_lint --machine` | the installed unit (and timer) equals the rendered record | a unit edited by hand or left from an older record is not the record |
| `service_active` | stop | `deploy_lint --machine` | the service unit is active; a scheduled service checks its timer | a declared service that is not running is not serving |
| `service_health_live` | stop | `deploy_lint --machine` | the health address answers 200 with JSON `{service, version}` and the version equals the runtime-installed version | a port that accepts connections but fails the route or runs old code is not healthy |
| `service_runtime` | stop | `deploy_lint --machine` | the running process comes from the current runtime generation; a scheduled record has no long-running process to inspect | a process started from a checkout or before the last switch survives updates |

The route-answer half of health is live: `service_health` reads the declaration, and
`service_health_live` asks the address. The static check does not prove that package code answers
a route from the source; that half is `service_health_live`. The six declaration rules belong to
the service pattern of the add-on that ships services; the core has no service record, so a
reviewer of that add-on holds them, and the core page only keeps their wording.

## 6. Exceptions

A finding can be waived only in `.lekalo14/exceptions.yaml`, with its reason recorded there; see
[`pattern.md`](pattern.md) § 6 for the shape. The entry must match a real finding, and the reason
states when it ends. A hand-written unit template is not an exception: delete it and let the
record render the unit. A service whose name does not start with the plugin name is not an
exception either; rename the record and its unit.

```yaml
src/sample/service_/service.py:
  service_environment: the legacy unit keeps its old environment until the next release
```

The entry states why the exception exists and when it may end.

## 7. Moving old ones

1. Add `service_/service.py` to the package and declare one `ServiceRecord` per service.
2. Move the command, port, health path, restart policy, wait, schedule and environment from the
   `.service`/`.timer` template and the installer constants into the record.
3. Delete the hand-written `.service` and `.timer` templates from the package.
4. Install the unit and timer through `systemd_service_record_install` from the release tool, and
   replace the installer's own port and command constants with the record. The release tool
   restarts every changed or updated service whose `may_restart` is true, and compares
   systemd's `MainPID` and `ExecMainStartTimestampMonotonic` before and after the restart; an
   unchanged process is an error even when health answers right. The install function itself
   never restarts.
5. Declare the records through the `clacoto.services` entry point spelled
   `<package>.service_.service:SERVICES`, a list of `ServiceRecord` objects.
6. Give every ported service a `/health` route that answers 200 with `{"service", "version"}`.
7. Run `lekalo14 check .` and then the live rules with `deploy_lint --machine`.
