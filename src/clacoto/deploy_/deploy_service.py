"""The service records of a release: discovery, stored shapes, unit names and spare-port checks.

Search: release service records, discover service units, spare-port service check, unit names.
Documentation: deploy_ship
"""
import json
import os
import shlex
import socket
import time
from pathlib import Path
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.deploy_.deploy_integrate import (
    deploy_integrate_shared_env_for_python,
    deploy_integrate_shared_normalize_name,
    deploy_integrate_shared_run,
    deploy_integrate_shared_spawn,
    deploy_integrate_shared_stop,
    deploy_integrate_shared_tail,
)
from clacoto_tools.systemd_.systemd_service_record import (
    SERVICE_RECORD_UNIT_DIR,
    ServiceRecord,
    systemd_service_record_command_check,
    systemd_service_record_health_ask,
)

_SHIP_SERVICE_DISCOVER = (
    "import json\n"
    "from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_discover\n"
    "got = systemd_service_record_discover()\n"
    "records = []\n"
    "for item in got.get('records', []):\n"
    "    records.append({\n"
    "        'name': item.name, 'description': item.description, 'command': item.command,\n"
    "        'port': item.port, 'health': item.health, 'may_restart': item.may_restart,\n"
    "        'wait_s': item.wait_s, 'schedule': item.schedule, 'env': dict(item.env),\n"
    "        'replaces': list(item.replaces), 'after_release': item.after_release,\n"
    "    })\n"
    "print(json.dumps({'records': records, 'errors': got.get('errors', [])}))\n"
)

def _ship_unit_dir():
    """The user unit directory, from the one constant on the tools face."""
    return Path(os.path.expanduser(SERVICE_RECORD_UNIT_DIR))

def _ship_free_port():
    with socket.socket() as handle:
        handle.bind(('127.0.0.1', 0))
        return handle.getsockname()[1]

def _ship_service_discover(env_python, timeout, log=None):
    if not env_python:
        return [], 'no environment interpreter to read service records'
    runtime = Path(env_python).parent.parent
    done = deploy_integrate_shared_run(
        [env_python, '-c', _SHIP_SERVICE_DISCOVER], cwd=runtime,
        env=deploy_profile_env(), timeout=timeout, log=log, display='discover service records')
    if done['timeout']:
        return [], f'service record discovery timed out after {timeout:g} s'
    if done['rc'] != 0:
        return [], 'service record discovery failed: ' + (
            deploy_integrate_shared_tail(done['out'], 1) or f'rc {done["rc"]}')
    lines = [one for one in done['out'].splitlines() if one.strip()]
    try:
        got = json.loads(lines[-1]) if lines else None
    except ValueError:
        got = None
    if not isinstance(got, dict):
        return [], 'service record discovery returned no JSON'
    errors = got.get('errors') or []
    if errors:
        bits = [f'{one.get("package", "?")}: {one.get("reason", "?")}'
                for one in errors if isinstance(one, dict)]
        return [], 'service records cannot be read: ' + '; '.join(bits or ['unknown error'])
    try:
        records = [ServiceRecord(**one) for one in got.get('records') or []
                   if isinstance(one, dict)]
    except (TypeError, ValueError) as bad:
        return [], f'service record is invalid: {bad}'
    return records, ''

def _ship_record_payload(record):
    """The JSON-safe shape of one ServiceRecord, including the release fields."""
    return {
        'name': record.name,
        'description': record.description,
        'command': record.command,
        'port': record.port,
        'health': record.health,
        'may_restart': record.may_restart,
        'wait_s': record.wait_s,
        'schedule': record.schedule,
        'env': dict(record.env),
        'replaces': list(record.replaces),
        'after_release': record.after_release,
    }

def _ship_records(rows):
    """ServiceRecords from their stored shape; a broken row raises ValueError or TypeError."""
    return [ServiceRecord(**one) for one in rows or [] if isinstance(one, dict)]

def _ship_stored_services(payload):
    """The `services` part of a release file; an empty dict when the release has none yet."""
    stored = payload.get('services') if isinstance(payload, dict) else None
    return stored if isinstance(stored, dict) else {}

def _ship_record_units(records):
    """The unit file names the records own: a service each, a timer for a scheduled one."""
    units = []
    for record in records:
        units.append(f'{record.name}.service')
        if record.schedule:
            units.append(f'{record.name}.timer')
    return units

def _ship_units_leaving(records, previous_records):
    """`(replaced, removed)`: old names the records supersede; units of records that disappeared."""
    replaced = list(dict.fromkeys(unit for record in records for unit in record.replaces))
    gone = set(_ship_record_units(previous_records)) - set(_ship_record_units(records))
    return replaced, sorted(gone - set(replaced))

def _ship_service_version(record, packages):
    best = ''
    version = ''
    for one in packages or []:
        name = deploy_integrate_shared_normalize_name(one.get('name'))
        if record.name == name or record.name.startswith(name + '-'):
            if len(name) > len(best):
                best, version = name, str(one.get('version') or '')
    return version

def _ship_service_answer(record, answer, expected, old_expected=''):
    """The health answer check; returns `(error, still_old)`."""
    data = answer.get('json')
    if not isinstance(data, dict):
        return f'service {record.name}: health answer is not JSON', False
    if str(data.get('service') or '') != record.name:
        return f'service {record.name}: health names {data.get("service")!r}', False
    got = str(data.get('version') or '')
    if got == expected:
        return '', False
    if old_expected and got == old_expected:
        return '', True
    if old_expected:
        return (f'service {record.name}: version {got!r} is neither installed {expected!r} '
                f'nor previous {old_expected!r}'), False
    return f'service {record.name}: version {got!r} != installed {expected!r}', False

def _ship_service_wait(record, expected, deadline, spare=None, proc=None, old_expected=''):
    """Ask health until the deadline; a wrong answer is not final before the deadline.

    Returns `(error, still_old)`; on timeout the last answer is in the error.
    """
    last = ''
    while True:
        remaining = deadline - time.monotonic()
        answer = systemd_service_record_health_ask(
            record, port=spare, timeout=min(1.0, max(0.05, remaining)))
        if answer.get('ok'):
            error, still_old = _ship_service_answer(record, answer, expected, old_expected)
            if not error:
                return '', still_old
            last = error
        else:
            where = 'spare-port' if spare is not None else 'live'
            last = f'{where} health is red: {answer.get("reason") or "no answer"}'
        if proc is not None and proc.poll() is not None:
            return f'service {record.name}: spare-port start exited with {proc.returncode}', False
        if time.monotonic() >= deadline:
            where = 'spare-port' if spare is not None else 'live'
            return f'service {record.name}: {where} health is red: {last}', False
        time.sleep(0.1)

def _ship_service_precheck(records, payload, env_python, main, profile, log):
    service_limit = deploy_ship_release._ship_timeout(profile, 'service')
    packages = payload.get('packages') or []
    for record in records:
        if not record.port:
            continue
        expected = _ship_service_version(record, packages)
        if not expected:
            return f'service {record.name}: no release package version to compare'
        try:
            spare = _ship_free_port()
            argv = shlex.split(systemd_service_record_command_check(
                record, Path(env_python).parent.parent, spare))
        except (OSError, ValueError) as bad:
            return f'service {record.name}: spare-port command failed: {bad}'
        env = deploy_integrate_shared_env_for_python(env_python)
        env.update(dict(record.env))
        try:
            proc = deploy_integrate_shared_spawn(
                argv, cwd=main or Path(env_python).parent.parent, env=env, log=log)
        except OSError as bad:
            return f'service {record.name}: spare-port start failed: {bad}'
        deadline = time.monotonic() + service_limit
        try:
            error, _still = _ship_service_wait(record, expected, deadline, spare, proc)
            if error:
                return error
        finally:
            deploy_integrate_shared_stop(proc)
    return ''


def _ship_dropin_check(records):
    """'' when no drop-in of our units sets an ExecStart; an error naming the file or ''.

    A `<unit>.service.d/*.conf` overrides the unit file the record renders: the release
    would restart a different command than the record declares. The check runs before the
    switch, while the machine is still wholly old; the restart re-reads the effective
    ExecStart from systemd and catches a drop-in that appears in between.
    """
    unit_dir = _ship_unit_dir()
    for record in records:
        drop_dir = unit_dir / f'{record.name}.service.d'
        try:
            confs = sorted(drop_dir.glob('*.conf'))
        except OSError:
            continue
        for conf in confs:
            try:
                lines = conf.read_text(encoding='utf-8').splitlines()
            except OSError:
                continue
            for line in lines:
                if line.strip().startswith('ExecStart='):
                    return (f'drop-in {conf} sets ExecStart for {record.name}.service; '
                            'the record renders the unit without it; next: remove the '
                            'drop-in, or render its command into the record, then re-run '
                            'the release')
    return ''
