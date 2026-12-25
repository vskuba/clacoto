"""The unit snapshot and restore of a release.

Search: snapshot systemd units, restore service units, systemctl show a unit, daemon-reload.
Documentation: deploy_ship
"""
import os
import shlex
from pathlib import Path
from clacoto.deploy_ import deploy_service
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.deploy_.deploy_integrate import (
    deploy_integrate_shared_run,
    deploy_integrate_shared_tail,
)

def _ship_unit_show(unit, main, log, timeout):
    """Read systemd's state fields for one unit; returns `(fields, error)`."""
    argv = ['systemctl', '--user', 'show', unit,
            '--property=UnitFileState', '--property=ActiveState',
            '--property=MainPID', '--property=ExecMainStartTimestampMonotonic',
            '--property=ExecStart']
    display = shlex.join(argv)
    done = deploy_integrate_shared_run(
        argv, cwd=main or Path.cwd(), env=deploy_profile_env(), timeout=timeout, log=log,
        display=display)
    if done['timeout']:
        return {}, f'systemctl show {unit} timed out after {timeout:g} s'
    if done['rc'] != 0:
        return {}, f'systemctl show {unit} failed (rc {done["rc"]})'
    fields = {}
    for line in (done['out'] or '').splitlines():
        key, sep, value = line.partition('=')
        if sep:
            fields[key.strip()] = value.strip()
    return fields, ''

def _ship_systemctl_run(res, log, main, argv, timeout):
    """Run one systemctl command, record it and return an error or ''."""
    display = shlex.join(argv)
    res['commands'].append(display)
    done = deploy_integrate_shared_run(
        argv, cwd=main or Path.cwd(), env=deploy_profile_env(), log=log, timeout=timeout,
        display=display)
    if done['timeout']:
        return f'{display} timed out after {timeout:g} s'
    if done['rc'] != 0:
        return (f'{display} failed (rc {done["rc"]}): '
                f'{deploy_integrate_shared_tail(done["out"], 1)}')
    return ''

def _ship_service_snapshot(units, main, log, timeout, masked_units=frozenset()):
    """Capture the kind (file, link and its target, or absent), text, enabled and active
    state of every unit a release may touch, so the rollback puts each one back exactly.

    A masked unit of ours (a link to `/dev/null`) stops the release before the switch:
    installing over it would silently unmask a unit the owner masked on purpose.
    """
    unit_dir = deploy_service._ship_unit_dir()
    snapshot = {}
    for unit in sorted(set(units)):
        path = unit_dir / unit
        entry = {'text': None, 'kind': 'absent', 'target': ''}
        try:
            if path.is_symlink():
                entry['kind'] = 'link'
                entry['target'] = os.readlink(path)
                if unit in masked_units and entry['target'] == '/dev/null':
                    return None, (f'unit {unit} is masked (linked to /dev/null); the release '
                                  'would unmask it; next: unmask the unit, or remove it from '
                                  'the release, then run the release again')
            elif path.is_file():
                entry['kind'] = 'file'
                entry['text'] = path.read_text(encoding='utf-8')
        except OSError as bad:
            return None, f'cannot read unit {path}: {bad}'
        fields, error = _ship_unit_show(unit, main, log, timeout)
        if error and (path.is_symlink() or path.is_file()):
            return None, error
        state = str(fields.get('UnitFileState') or '')
        active = str(fields.get('ActiveState') or '')
        entry.update({
            'enabled': state in ('enabled', 'enabled-runtime'),
            'active': active == 'active',
            'unit_file_state': state,
            'active_state': active,
        })
        snapshot[unit] = entry
    return snapshot, ''

def _ship_service_restore_snapshot(res, log, main, data_dir, payload, profile):
    """Put every snapshotted unit back: old text or absence, enabled, active and daemon-reload.

    Never asks the old environment for records: the release file is the only source.
    """
    snapshot = deploy_service._ship_stored_services(payload).get('snapshot')
    if not isinstance(snapshot, dict):
        return 'no service snapshot stored; units were not restored'
    timeout = deploy_ship_release._ship_timeout(profile, 'service')
    unit_dir = deploy_service._ship_unit_dir()
    errors = []
    for unit in sorted(snapshot):
        argv = ['systemctl', '--user', 'stop', unit]
        display = shlex.join(argv)
        res['commands'].append(display)
        deploy_integrate_shared_run(
            argv, cwd=main or Path.cwd(), env=deploy_profile_env(), log=log, timeout=timeout,
            display=display)
    for unit, entry in sorted(snapshot.items()):
        path = unit_dir / unit
        kind = entry.get('kind') if isinstance(entry, dict) else None
        try:
            if kind == 'link':
                if path.is_symlink() or path.exists():
                    path.unlink()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.symlink_to(entry.get('target') or '')
            elif kind == 'file' or (kind is None and entry.get('text') is not None):
                if path.is_symlink():
                    path.unlink()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(entry.get('text') or '', encoding='utf-8')
            else:
                if path.exists() or path.is_symlink():
                    path.unlink()
        except OSError as bad:
            errors.append(f'cannot restore {path}: {bad}')
    reload_error = _ship_systemctl_run(
        res, log, main, ['systemctl', '--user', 'daemon-reload'], timeout)
    if reload_error:
        errors.append(reload_error)
    for unit, entry in sorted(snapshot.items()):
        if not isinstance(entry, dict):
            continue
        action = 'enable' if entry.get('enabled') else 'disable'
        argv = ['systemctl', '--user', action, unit]
        display = shlex.join(argv)
        res['commands'].append(display)
        done = deploy_integrate_shared_run(
            argv, cwd=main or Path.cwd(), env=deploy_profile_env(), log=log, timeout=timeout,
            display=display)
        if entry.get('enabled') and done['rc'] != 0:
            errors.append(f'{display} failed (rc {done["rc"]})')
        if entry.get('active'):
            start = ['systemctl', '--user', 'start', unit]
            error = _ship_systemctl_run(res, log, main, start, timeout)
            if error:
                errors.append(error)
    return '; '.join(errors)
