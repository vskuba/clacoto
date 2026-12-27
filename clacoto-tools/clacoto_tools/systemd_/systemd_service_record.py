"""The service record: one frozen declaration per service, rendered to a user unit and timer.

Search: service record, render systemd unit from record, install a service unit from record,
check a service on another port, ask a service health address, discover clacoto.services records.

Documentation: systemd_service

A service is described once, in the package's `service_/service.py`, as a frozen `ServiceRecord`.
This module turns that record into the systemd user unit (and timer, when the service has a
schedule), installs or refreshes it without rewriting an unchanged file, builds the command for
a pre-switch check on another port, and asks the health address. It reuses the existing
`systemd_*` tools for the unit mechanics. Records are discovered only through the
`clacoto.services` entry-point group; there is one spelling of the entry point:
`<package>.service_.service:SERVICES`, a list of records.
"""
from __future__ import annotations

import importlib.metadata
import json
import os
import re
import shlex
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from clacoto_tools.systemd_.systemd_unit import (
    systemd_unit_backup,
    systemd_unit_exec_start,
    systemd_unit_install,
    systemd_unit_render,
)

SERVICE_RECORD_EXTENSION_GROUP = 'clacoto.services'
SERVICE_RECORD_UNIT_DIR = '~/.config/systemd/user'
_SERVICE_RECORD_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.@-]*$')
_SERVICE_RECORD_ENV_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
_SERVICE_RECORD_INTERVAL_RE = re.compile(r'^\d+(?:\.\d+)?(?:ms|us|s|min|m|h|d)$')
_SERVICE_RECORD_INTERPRETERS = frozenset(('python', 'python3', 'sh', 'bash', 'env'))


@dataclass(frozen=True)
class ServiceRecord:
    """One service: its name, command, port, health path, restart policy, schedule, env and release hooks.

    Search: service declaration, systemd service record, service name command port health,
    service replaces old unit, service after release step.

    `wait_s` is the pause systemd makes before restarting a failed running service (`RestartSec`); it
    is not the release health deadline.  `replaces` names older units (with `.service` or `.timer`
    suffix) this record supersedes, so the release stops, disables and removes them before starting
    the new unit.  `after_release` is one optional person-run command printed by the release; the
    release never runs it.
    """
    name: str
    description: str
    command: str
    port: int = 0
    health: str = ''
    may_restart: bool = True
    wait_s: int = 2
    schedule: str = ''
    env: dict = None
    replaces: tuple = ()
    after_release: str = ''

    def __post_init__(self):
        name = self.name
        _systemd_service_record_validate_name(name)
        _systemd_service_record_validate_text(name, 'description', self.description)
        _systemd_service_record_validate_command(name, self.command)
        if isinstance(self.port, bool) or not isinstance(self.port, int) \
                or not 0 <= self.port <= 65535:
            raise ValueError(
                f"service {name!r}: field 'port' must be an integer 0..65535, "
                f"found {self.port!r}")
        if not isinstance(self.health, str):
            raise ValueError(
                f"service {name!r}: field 'health' must be a string, found {self.health!r}")
        if self.port and not self.health.strip():
            raise ValueError(
                f"service {name!r}: field 'health' is required with port {self.port}, "
                "found an empty path")
        if self.port and self.health != '/health':
            raise ValueError(
                f"service {name!r}: field 'health' must be '/health' with port {self.port}, "
                f"found {self.health!r}")
        if not self.port and self.health.strip():
            raise ValueError(
                f"service {name!r}: field 'health' must be empty without a port, "
                f"found {self.health!r}")
        if not isinstance(self.may_restart, bool):
            raise ValueError(
                f"service {name!r}: field 'may_restart' must be a boolean, "
                f"found {self.may_restart!r}")
        if isinstance(self.wait_s, bool) or not isinstance(self.wait_s, int) or self.wait_s < 0:
            raise ValueError(
                f"service {name!r}: field 'wait_s' must be a non-negative integer, "
                f"found {self.wait_s!r}")
        if not isinstance(self.schedule, str):
            raise ValueError(
                f"service {name!r}: field 'schedule' must be a string, found {self.schedule!r}")
        if '\n' in self.schedule or '\r' in self.schedule:
            raise ValueError(
                f"service {name!r}: field 'schedule' must be one line, found a newline")
        if isinstance(self.replaces, str) or not isinstance(self.replaces, (tuple, list)):
            raise ValueError(
                f"service {name!r}: field 'replaces' must be a tuple of unit names, "
                f"found {self.replaces!r}")
        replaces = []
        for unit in self.replaces:
            if not isinstance(unit, str) or not unit.endswith(('.service', '.timer')):
                raise ValueError(
                    f"service {name!r}: field 'replaces' names must end with .service or .timer, "
                    f"found {unit!r}")
            _systemd_service_record_validate_name(unit[:-len('.service')]
                                                  if unit.endswith('.service')
                                                  else unit[:-len('.timer')])
            replaces.append(unit)
        if len(set(replaces)) != len(replaces):
            raise ValueError(f"service {name!r}: field 'replaces' has a repeated unit name")
        object.__setattr__(self, 'replaces', tuple(replaces))
        if not isinstance(self.after_release, str):
            raise ValueError(
                f"service {name!r}: field 'after_release' must be a string, "
                f"found {self.after_release!r}")
        if '\n' in self.after_release or '\r' in self.after_release:
            raise ValueError(
                f"service {name!r}: field 'after_release' must be one line, found a newline")
        env = {} if self.env is None else self.env
        if not isinstance(env, Mapping):
            raise ValueError(
                f"service {name!r}: field 'env' must be a mapping, found {type(env).__name__}")
        clean = {}
        for key, value in env.items():
            if not isinstance(key, str) or not _SERVICE_RECORD_ENV_NAME_RE.match(key):
                raise ValueError(
                    f"service {name!r}: field 'env' has a bad variable name {key!r}")
            if not isinstance(value, str):
                raise ValueError(
                    f"service {name!r}: field 'env' value for {key!r} must be a string, "
                    f"found {value!r}")
            if '\n' in value or '\r' in value:
                raise ValueError(
                    f"service {name!r}: field 'env' value for {key!r} must be one line")
            clean[key] = value
        object.__setattr__(self, 'env', MappingProxyType(clean))


def systemd_service_record_unit(record: ServiceRecord, runtime_dir) -> str:
    """Render the systemd user service unit of a record from the runtime environment.

    Search: render service unit from record, service record to systemd unit, ExecStart from current environment.

    Args:
        record: the service declaration.
        runtime_dir: the runtime environment directory (the stable `.../venvs/current` address);
            the console script is looked up beside its `bin/python`.

    Returns:
        str: the rendered unit text.
    """
    exec_start = _systemd_service_record_exec_start(record, runtime_dir)
    lines = [
        '[Unit]',
        f'Description={record.description}',
    ]
    if not record.schedule:
        lines.append('StartLimitIntervalSec=0')
    lines.extend([
        '',
        '[Service]',
        f'Type={"oneshot" if record.schedule else "simple"}',
    ])
    for key in sorted(record.env):
        lines.append(f'Environment="{_systemd_service_record_env_quote(key, record.env[key])}"')
    lines.extend([
        f'ExecStart={exec_start}',
        'WorkingDirectory=%h',
    ])
    if not record.schedule:
        lines.extend([
            'Restart=on-failure',
            f'RestartSec={record.wait_s}',
        ])
    if not record.schedule:
        lines.extend([
            '',
            '[Install]',
            'WantedBy=default.target',
        ])
    return '\n'.join(lines) + '\n'


def systemd_service_record_timer(record: ServiceRecord, runtime_dir) -> str:
    """Render the systemd user timer of a scheduled record; empty when the record has no schedule.

    Search: render service timer from record, OnCalendar service timer, scheduled service unit.

    Args:
        record: the service declaration.
        runtime_dir: the runtime environment directory (used only to validate the command).

    Returns:
        str: the timer text, or '' for a service that keeps running.
    """
    if not record.schedule:
        return ''
    _systemd_service_record_exec_start(record, runtime_dir)
    interval = bool(_SERVICE_RECORD_INTERVAL_RE.match(record.schedule))
    schedule = ['OnActiveSec=' + record.schedule, 'OnUnitActiveSec=' + record.schedule] \
        if interval else ['OnCalendar=' + record.schedule, 'Persistent=true']
    return '\n'.join([
        '[Unit]',
        f'Description=Run {record.description} on schedule',
        '',
        '[Timer]',
        *schedule,
        'AccuracySec=30s',
        f'Unit={record.name}.service',
        '',
        '[Install]',
        'WantedBy=timers.target',
    ]) + '\n'


def systemd_service_record_render(record: ServiceRecord, runtime_dir) -> dict:
    """Render both parts of a record: the service unit and the timer (empty when unscheduled).

    Search: render service record, service unit and timer text, render a systemd service.
    """
    return {
        'service': systemd_service_record_unit(record, runtime_dir),
        'timer': systemd_service_record_timer(record, runtime_dir),
    }


def systemd_service_record_install(record: ServiceRecord, runtime_dir, *, unit_dir=None,
                                   dry_run: bool = False, now=None, runner=None) -> dict:
    """Install or refresh a service record's unit and timer; an unchanged unit is left alone.

    Search: install service record, refresh systemd unit from record, install service timer from record,
    unchanged service unit no write no restart.

    This function never restarts a running service. The release tool restarts every changed or
    updated service with `may_restart` after this function returns; `may_restart` is that release
    policy, not the unit's `Restart=` directive.

    Args:
        record: the service declaration.
        runtime_dir: the runtime environment directory (the stable `.../venvs/current` address).
        unit_dir: the user unit directory; None — `~/.config/systemd/user`.
        dry_run: announce the writes, write nothing, run nothing.
        now: epoch seconds pinning the backup stamp (tests).
        runner: `runner(argv, **kwargs)` instead of `subprocess.run` (tests mock systemctl).

    Returns:
        dict: `{action, dest, backup, commands, units}`. `action` is 'written', 'would write'
        or 'unchanged'. An unchanged service and timer cause no write, no backup and no
        systemctl command; a changed unit is backed up with a stamp before the rewrite.
    """
    spot = Path(unit_dir).expanduser() if unit_dir else \
        Path(os.path.expanduser(SERVICE_RECORD_UNIT_DIR))
    service_path = spot / f'{record.name}.service'
    timer_path = spot / f'{record.name}.timer'
    service_text = systemd_service_record_unit(record, runtime_dir)
    timer_text = systemd_service_record_timer(record, runtime_dir) if record.schedule else ''
    service_changed = not service_path.is_file() \
        or service_path.read_text(encoding='utf-8') != service_text
    timer_changed = bool(timer_text) and (
        not timer_path.is_file() or timer_path.read_text(encoding='utf-8') != timer_text)
    timer_removed = not timer_text and timer_path.is_file()
    if not service_changed and not timer_changed and not timer_removed:
        return {'action': 'unchanged', 'dest': str(service_path), 'backup': None,
                'commands': [], 'units': []}
    if dry_run:
        commands = ['systemctl --user daemon-reload']
        if service_changed and not record.schedule:
            commands.append(f'systemctl --user enable --now {record.name}.service')
        if timer_changed:
            commands.append(f'systemctl --user enable --now {record.name}.timer')
        if timer_removed:
            commands.append(f'systemctl --user disable --now {record.name}.timer')
        return {'action': 'would write', 'dest': str(service_path), 'backup': None,
                'commands': commands, 'units': []}
    units = []
    if service_changed:
        units.append(systemd_unit_install(
            service_path, service_text, f'{record.name}.service', dry_run=False, now=now,
            runner=runner, skip_unchanged=True, enable=not bool(record.schedule)))
    if timer_changed:
        units.append(systemd_unit_install(
            timer_path, timer_text, f'{record.name}.timer', dry_run=False, now=now,
            runner=runner, skip_unchanged=True, enable=True))
    if timer_removed:
        backup = systemd_unit_backup(timer_path, now)
        timer_path.unlink()
        run = runner or _systemd_service_record_runner
        run(['systemctl', '--user', 'daemon-reload'])
        run(['systemctl', '--user', 'disable', '--now', f'{record.name}.timer'])
        units.append({'action': 'written', 'dest': str(timer_path), 'backup': str(backup),
                      'commands': ['systemctl --user daemon-reload',
                                   f'systemctl --user disable --now {record.name}.timer']})
    commands = []
    for one in units:
        commands.extend(one.get('commands') or [])
    backup = next((one.get('backup') for one in units if one.get('backup')), None)
    return {'action': 'written', 'dest': str(service_path), 'backup': backup,
            'commands': commands, 'units': units}


def systemd_service_record_command_check(record: ServiceRecord, runtime_dir, port: int) -> str:
    """The command that starts the record on another port for the check before a switch.

    Search: service check on another port, pre-switch service command, start service on spare port.
    """
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError(
            f"service {record.name!r}: field 'port' must be an integer 1..65535 for the check, "
            f"found {port!r}")
    if not record.port:
        raise ValueError(
            f"service {record.name!r}: field 'port' is 0; there is no port to move for the check")
    if port == record.port:
        raise ValueError(
            f"service {record.name!r}: field 'port' check port must differ from {record.port}, "
            f"found {port}")
    return _systemd_service_record_exec_start(record, runtime_dir, port=port)


def systemd_service_record_health_url(record: ServiceRecord, *, port: int = None,
                                      host: str = '127.0.0.1') -> str:
    """The health address of a record; an explicit port replaces the record's live port.

    Search: service health url, health address of a service, check service health path.
    """
    target = record.port if port is None else port
    if not record.port or not record.health:
        raise ValueError(
            f"service {record.name!r}: field 'health' has no address without a port")
    return f'http://{host}:{target}{record.health}'


def systemd_service_record_health_ask(record: ServiceRecord, *, port: int = None,
                                      host: str = '127.0.0.1', timeout: float = 2.0,
                                      opener=None) -> dict:
    """Ask the health address; any status other than 200 or a timeout is a failure with reason.

    Search: ask service health, check service answers 200, service health timeout reason.

    The contract is HTTP 200 with a small JSON object `{"service", "version"}`. The answer
    carries the parsed `json` and the raw `body` for the caller to compare with the record and
    the installed runtime version.

    Args:
        record: the service declaration.
        port: an explicit port; None — the record's live port.
        host: the host of the health address; own machine by default.
        timeout: seconds the address may take.
        opener: `opener(url, timeout=...)` instead of `urllib.request.urlopen` (tests).

    Returns:
        dict: `{ok, status, url, reason, body, json}`; `status` is the HTTP status or None on
        a timeout, `body` is the decoded response body and `json` its parsed object or None.
    """
    url = systemd_service_record_health_url(record, port=port, host=host)
    ask = opener or urllib.request.urlopen
    body = ''
    payload = None
    try:
        response = ask(url, timeout=timeout)
        try:
            status = getattr(response, 'status', None)
            if status is None:
                status = response.getcode()
            raw = response.read() if hasattr(response, 'read') else b''
            if isinstance(raw, bytes):
                body = raw.decode('utf-8', errors='replace')
            elif isinstance(raw, str):
                body = raw
        finally:
            close = getattr(response, 'close', None)
            if callable(close):
                close()
    except urllib.error.HTTPError as err:
        return {'ok': False, 'status': err.code, 'url': url,
                'reason': f'HTTP {err.code} {err.reason}', 'body': body, 'json': payload}
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        reason = getattr(err, 'reason', None) or f'{type(err).__name__}: {err}'
        return {'ok': False, 'status': None, 'url': url, 'reason': str(reason),
                'body': body, 'json': payload}
    if body.strip():
        try:
            payload = json.loads(body)
        except ValueError:
            payload = None
    if status != 200:
        return {'ok': False, 'status': status, 'url': url,
                'reason': f'HTTP {status} instead of 200', 'body': body, 'json': payload}
    return {'ok': True, 'status': 200, 'url': url, 'reason': '', 'body': body, 'json': payload}


def systemd_service_record_discover(*, with_owners: bool = False) -> dict:
    """Every service record the installed packages declare, with the packages that failed.

    Search: read service records, discover clacoto.services, installed service declarations,
    service entry point spelling, service records by owning distribution.

    The one spelling of an entry point is `<package>.service_.service:SERVICES`, where
    `SERVICES` is a list of `ServiceRecord` objects. A package whose entry point is misspelled,
    does not load, or is not that list is reported in `errors` with its package and reason, so
    the caller can decide; it is never silently dropped.

    Args:
        with_owners: add an `owners` table mapping the owning distribution name to its loaded
            records. The default answer keeps its shape `{records, errors}`.

    Returns:
        dict: `{records, errors}`. `records` is the list of `ServiceRecord` objects in entry-point
        order; `errors` is a list of `{package, reason}` objects. With `with_owners=True` the
        dict also carries `owners`: `{distribution name: [ServiceRecord, ...]}`.
    """
    records = []
    errors = []
    owners = {}
    try:
        points = importlib.metadata.entry_points(group=SERVICE_RECORD_EXTENSION_GROUP)
    except Exception as err:                              # noqa: BLE001 — report the broken discovery
        out = {'records': records,
               'errors': [{'package': SERVICE_RECORD_EXTENSION_GROUP,
                           'reason': f'{type(err).__name__}: {err}'}]}
        if with_owners:
            out['owners'] = owners
        return out
    for point in points:
        package = _systemd_service_record_package(point)
        owner = _systemd_service_record_owner(point)
        value = str(getattr(point, 'value', '') or '')
        module, _, attr = value.partition(':')
        if attr != 'SERVICES' or not module.endswith('.service_.service') \
                or len(module.split('.')) < 3:
            errors.append({'package': package,
                           'reason': 'entry point must be <package>.service_.service:SERVICES, '
                                     f'found {value!r}'})
            continue
        try:
            raw = point.load()
            loaded = _systemd_service_record_registration(raw)
            records.extend(loaded)
            owners.setdefault(owner, []).extend(loaded)
        except Exception as err:                          # noqa: BLE001 — report the broken package
            errors.append({'package': package, 'reason': f'{type(err).__name__}: {err}'})
    out = {'records': records, 'errors': errors}
    if with_owners:
        out['owners'] = owners
    return out


def _systemd_service_record_validate_name(name) -> None:
    if not isinstance(name, str) or not _SERVICE_RECORD_NAME_RE.match(name):
        raise ValueError(
            f"service {name!r}: field 'name' must be a systemd unit base name, found {name!r}")


def _systemd_service_record_validate_text(name, field, value) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"service {name!r}: field {field!r} must be a non-empty string, found {value!r}")
    if '\n' in value or '\r' in value:
        raise ValueError(
            f"service {name!r}: field {field!r} must be one line, found a newline")


def _systemd_service_record_validate_command(name, command) -> None:
    _systemd_service_record_validate_text(name, 'command', command)
    try:
        parts = shlex.split(command)
    except ValueError as err:
        raise ValueError(
            f"service {name!r}: field 'command' is not a shell command: {err}") from err
    if not parts:
        raise ValueError(
            f"service {name!r}: field 'command' must name a console script, found empty")
    script = parts[0]
    base = Path(script).name
    if '/' in script or '\\' in script or script.startswith(('~', '.')) \
            or base in _SERVICE_RECORD_INTERPRETERS or base.startswith('python') \
            or base.endswith('.py'):
        raise ValueError(
            f"service {name!r}: field 'command' must start with a console script, "
            f"found interpreter or path {script!r}")


def _systemd_service_record_exec_start(record: ServiceRecord, runtime_dir, port=None) -> str:
    try:
        parts = shlex.split(record.command)
    except ValueError as err:
        raise ValueError(
            f"service {record.name!r}: field 'command' is not a shell command: {err}") from err
    script = parts[0]
    python = Path(runtime_dir) / 'bin' / 'python'
    found = systemd_unit_exec_start(str(python), script)
    if not found:
        raise ValueError(
            f"service {record.name!r}: field 'command' console script {script!r} is not "
            f"installed beside {python}")
    args = parts[1:]
    target = record.port if port is None else port
    if target:
        args = [*args, '--port', str(target)]
    return ' '.join(shlex.quote(one) for one in [found, *args])


def _systemd_service_record_env_quote(key: str, value: str) -> str:
    return f'{key}={value}'.replace('\\', '\\\\').replace('"', '\\"')


def _systemd_service_record_owner(point) -> str:
    """The distribution that declares a service entry point; a package-name fallback."""
    try:
        dist = getattr(point, 'dist', None)
        if dist is not None:
            name = getattr(dist, 'name', '') or ''
            if not name:
                metadata = getattr(dist, 'metadata', None)
                if metadata is not None:
                    name = metadata.get('Name', '') or ''
            if name:
                return str(name).strip()
    except Exception:                                     # noqa: BLE001 — fall back to the point name
        pass
    name = str(getattr(point, 'name', '') or '').strip()
    if name:
        return name
    return _systemd_service_record_package(point).replace('_', '-')


def _systemd_service_record_package(point) -> str:
    value = str(getattr(point, 'value', '') or '')
    module = value.partition(':')[0]
    parts = module.split('.')
    package = '.'.join(parts[:-2]) if len(parts) >= 3 else ''
    return package or str(getattr(point, 'name', '') or '') or '<unknown>'


def _systemd_service_record_registration(raw) -> list:
    if not isinstance(raw, list):
        raise ValueError(f'expected a list of ServiceRecord, found {type(raw).__name__}')
    out = []
    for row in raw:
        if not isinstance(row, ServiceRecord):
            raise ValueError(f'expected ServiceRecord, found {type(row).__name__}')
        out.append(row)
    return out


def _systemd_service_record_runner(args, **kwargs):
    import subprocess
    return subprocess.run(args, capture_output=True, text=True, check=False, **kwargs)
