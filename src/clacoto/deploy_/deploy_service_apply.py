"""Applying service records: install, replace, remove, restart and verify the process.

Search: apply service records, install service units, restart services, replace service unit.
Documentation: deploy_ship
"""
import re
import shlex
from pathlib import Path
from clacoto.deploy_ import deploy_service
from clacoto.deploy_ import deploy_service_snapshot
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.deploy_.deploy_integrate import deploy_integrate_shared_run
from clacoto_tools.systemd_.systemd_service_record import (
    systemd_service_record_install,
    systemd_service_record_timer,
)

def _ship_service_apply(res, log, main, profile, data_dir, payload=None):
    """Remove superseded units, install records, restart permitted services and timers.

    A restarted service must change systemd's MainPID and ExecMainStartTimestampMonotonic.
    """
    env_python = deploy_ship_release._ship_current_python(data_dir)
    timeout = deploy_ship_release._ship_timeout(profile, 'service')
    stored = deploy_service._ship_stored_services(payload)
    records, previous_records = [], []
    if isinstance(stored.get('records'), list):
        try:
            records = deploy_service._ship_records(stored.get('records'))
            previous_records = deploy_service._ship_records(stored.get('previous_records'))
        except (TypeError, ValueError) as bad:
            return [], f'service record is invalid: {bad}'
    else:
        records, error = deploy_service._ship_service_discover(env_python, timeout, log)
        if error:
            return [], error
    runtime = Path(env_python).parent.parent
    unit_dir = deploy_service._ship_unit_dir()
    snapshot = stored.get('snapshot') if isinstance(stored.get('snapshot'), dict) else {}
    replaced_units, removed_units = deploy_service._ship_units_leaving(records, previous_records)
    for unit in [*replaced_units, *removed_units]:
        path = unit_dir / unit
        entry = snapshot.get(unit) if isinstance(snapshot, dict) else None
        existed = path.is_file() or bool(entry and (
            entry.get('kind') in ('file', 'link') or entry.get('text') is not None
            or entry.get('enabled') or entry.get('active')))
        if not existed:
            continue
        stop = ['systemctl', '--user', 'stop', unit]
        display = shlex.join(stop)
        res['commands'].append(display)
        done = deploy_integrate_shared_run(
            stop, cwd=main or Path.cwd(), env=deploy_profile_env(), log=log, timeout=timeout,
            display=display)
        if done['rc'] != 0 and entry and entry.get('active') and (
                path.exists() or path.is_symlink()):
            return records, f'stop of {unit} failed (rc {done["rc"]})'
        disable = ['systemctl', '--user', 'disable', unit]
        display = shlex.join(disable)
        res['commands'].append(display)
        done = deploy_integrate_shared_run(
            disable, cwd=main or Path.cwd(), env=deploy_profile_env(), log=log, timeout=timeout,
            display=display)
        if done['rc'] != 0 and entry and entry.get('enabled') and (
                path.exists() or path.is_symlink()):
            return records, f'disable of {unit} failed (rc {done["rc"]})'
        try:
            if path.exists() or path.is_symlink():
                path.unlink()
        except OSError as bad:
            return records, f'remove of {unit} failed: {bad}'
    if replaced_units or removed_units:
        reload_error = deploy_service_snapshot._ship_systemctl_run(
            res, log, main, ['systemctl', '--user', 'daemon-reload'], timeout)
        if reload_error:
            return records, reload_error
    timer_changed = {}
    for record in records:
        if not record.schedule:
            continue
        new_timer = systemd_service_record_timer(record, runtime)
        old_timer = None
        if isinstance(snapshot.get(f'{record.name}.timer'), dict):
            old_timer = snapshot[f'{record.name}.timer'].get('text')
        timer_changed[record.name] = old_timer != new_timer
    for record in records:
        # A unit that is a link (a mask, or a hand-made link) is replaced by a regular
        # file: installing through the link would rewrite its target instead.
        for unit_name in (f'{record.name}.service',
                          f'{record.name}.timer' if record.schedule else None):
            if unit_name and (unit_dir / unit_name).is_symlink():
                try:
                    (unit_dir / unit_name).unlink()
                except OSError as bad:
                    return records, f'replace of {unit_name} failed: {bad}'
        try:
            installed = systemd_service_record_install(record, runtime)
        except Exception as bad:                     # noqa: BLE001 — install failure is a row
            return records, f'install of {record.name}.service failed: {bad}'
        res['commands'].extend(installed.get('commands') or [])
    for record in records:
        if record.schedule:
            if timer_changed.get(record.name, True):
                unit = f'{record.name}.timer'
                error = deploy_service_snapshot._ship_systemctl_run(
                    res, log, main, ['systemctl', '--user', 'restart', unit], timeout)
                if error:
                    return records, f'restart of {unit} failed: {error}'
            continue
        if not record.may_restart:
            continue
        unit = f'{record.name}.service'
        before, before_error = deploy_service_snapshot._ship_unit_show(unit, main, log, timeout)
        error = deploy_service_snapshot._ship_systemctl_run(
            res, log, main, ['systemctl', '--user', 'restart', unit], timeout)
        if error:
            if 'timed out after' in error:
                return records, f'restart of {unit} timed out after {timeout:g} s'
            return records, f'restart of {unit} failed: {error}'
        if before_error:
            return records, before_error
        after, error = deploy_service_snapshot._ship_unit_show(unit, main, log, timeout)
        if error:
            return records, error
        before_pid = str(before.get('MainPID') or '0')
        after_pid = str(after.get('MainPID') or '0')
        before_start = str(before.get('ExecMainStartTimestampMonotonic') or '')
        after_start = str(after.get('ExecMainStartTimestampMonotonic') or '')
        if before_pid == after_pid and before_start == after_start:
            return records, (f'restart of {unit} left the same process '
                             f'(MainPID {before_pid}, start {before_start or "unknown"})')
        exec_error = _ship_exec_start_matches(unit_dir / unit, after.get('ExecStart'))
        if exec_error:
            return records, exec_error
    return records, ''

def _ship_exec_start_matches(unit_path, effective):
    """'' when the effective ExecStart systemd reports equals the unit file's; an error or ''.

    A drop-in `<unit>.d/*.conf` overrides the unit file without touching it: after the
    restart, `systemctl show` reports the merged ExecStart, and a drop-in that changed it
    is a stop, not a silent different command. systemd prints the command as
    `{ path=... ; argv[]=<words joined by a space, no quotes> ; ignore_errors=... }`, so the
    file's words are joined the same way. A `%` specifier is expanded by systemd and cannot
    be compared; the drop-in check before the switch still covers that unit.
    """
    if not effective:
        return ''
    try:
        lines = Path(unit_path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return ''
    declared = [line.strip()[len('ExecStart='):] for line in lines
                if line.strip().startswith('ExecStart=')]
    if not declared or '%' in declared[0]:
        return ''
    try:
        wanted = ' '.join(shlex.split(declared[0]))
    except ValueError:
        return ''
    shown = re.search(r'argv\[\]=(.*?) ; ignore_errors=', str(effective))
    actual = shown.group(1) if shown else str(effective)
    if actual == wanted:
        return ''
    return (f'drop-in changes ExecStart of {Path(unit_path).name}: systemd says '
            f'{actual!r}, the unit file says {declared[0]!r}; '
            'next: remove the drop-in, or render it into the record, then re-run')
