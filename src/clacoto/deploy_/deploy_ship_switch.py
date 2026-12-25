"""The release switch: build beside, check, switch, restart, live check, publish, rollback.

Search: build release environment, check new environment, switch current, release services,
rollback a release, publish plugin copies last.
Documentation: deploy_ship
Builds the release generation beside the active one with the real plugin-venv builder,
checks it (including that installed plugin copies' launchers answer from it), switches
`venvs/current`, restarts the declared services, verifies the live machine and only then
publishes the plugin copies, so a red live check rolls back before any copy moves.
"""
import ast
import json
import os
import re
import shlex
import socket
import time
from pathlib import Path
from clacoto_tools.config_.config_root import config_root_layer_checkout
try:
    from claude_plugin.claude_plugin_venv import (
        claude_plugin_venv_probe,
        claude_plugin_venv_python_path,
        claude_plugin_venv_release_build,
        claude_plugin_venv_release_cleanup,
        claude_plugin_venv_release_switch,
    )
except ImportError:                                  # a checkout without the scripts floor on sys.path
    import sys
    _checkout = config_root_layer_checkout(__file__)
    _scripts = _checkout / 'scripts' if _checkout else None
    if _scripts is not None and _scripts.is_dir() and str(_scripts) not in sys.path:
        sys.path.insert(0, str(_scripts))
    from claude_plugin.claude_plugin_venv import (
        claude_plugin_venv_probe,
        claude_plugin_venv_python_path,
        claude_plugin_venv_release_build,
        claude_plugin_venv_release_cleanup,
        claude_plugin_venv_release_switch,
    )
from clacoto.deploy_.deploy_plugin import (deploy_plugin_identity, deploy_plugin_installed_info,
                                           deploy_plugin_registry_file)
from clacoto.deploy_.deploy_plugin_cache import deploy_plugin_cache_sweep
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.deploy_.deploy_integrate import (
    DEPLOY_SHARED_COMMAND_TIMEOUT,
    DEPLOY_SHARED_GIT_TIMEOUT,
    DEPLOY_SHARED_TAIL,
    DEPLOY_SHARED_TOOL_TIMEOUT,
    deploy_integrate_shared_env_for_python,
    deploy_integrate_shared_normalize_name,
    deploy_integrate_shared_spawn,
    deploy_integrate_shared_stop,
    deploy_integrate_shared_number,
    deploy_integrate_shared_row,
    deploy_integrate_shared_run,
    deploy_integrate_shared_tail,
)
from clacoto_tools.systemd_.systemd_service_record import (
    SERVICE_RECORD_UNIT_DIR,
    ServiceRecord,
    systemd_service_record_command_check,
    systemd_service_record_health_ask,
    systemd_service_record_install,
    systemd_service_record_timer,
)
from clacoto.deploy_.deploy_package_checks import deploy_package_checks_step
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_CURRENT_LINK,
    DEPLOY_SHIP_RELEASE_DIR,
    DEPLOY_SHIP_RELEASE_LOCK,
    DEPLOY_SHIP_VENVS_DIR,
    _ship_check_ranges,
    _ship_current_stamp,
    _ship_lock_release,
    _ship_package_roots,
    _ship_pinned_consumer_conflicts,
    _ship_pinned_library_line,
    _ship_read_release,
    _ship_registry_entries,
    _ship_release_lock_acquire,
    _ship_release_lock_still,
    _ship_release_mark,
    _ship_release_prepare,
    _ship_release_reset,
    _ship_release_state,
    _ship_write_release,
)

# Time limits, one place. The numbers are PROVISIONAL: the owner replaces them after the first
# real releases. A profile may tune each with the key named in DEPLOY_SHIP_TIMEOUT_KEYS.
DEPLOY_SHIP_BUILD_TIMEOUT = 1800.0
DEPLOY_SHIP_CHECK_TIMEOUT = 10.0
DEPLOY_SHIP_SERVICE_TIMEOUT = 30.0
DEPLOY_SHIP_TIMEOUTS = {
    'build': DEPLOY_SHIP_BUILD_TIMEOUT,
    'check': DEPLOY_SHIP_CHECK_TIMEOUT,
    'service': DEPLOY_SHIP_SERVICE_TIMEOUT,
    'switch': 30.0,
    'publish': DEPLOY_SHARED_TOOL_TIMEOUT,
}
DEPLOY_SHIP_TIMEOUT_KEYS = {'build': 'ship_build_timeout', 'service': 'ship_service_timeout',
                            'check': 'ship_check_timeout',
                            'switch': 'ship_switch_timeout',
                            'publish': 'ship_publish_timeout'}


def _ship_timeout(profile, kind):
    key = DEPLOY_SHIP_TIMEOUT_KEYS.get(kind)
    return deploy_integrate_shared_number(
        profile.get(key) if key else None, DEPLOY_SHIP_TIMEOUTS[kind])


def _ship_unit_dir():
    """The user unit directory, from the one constant on the tools face."""
    return Path(os.path.expanduser(SERVICE_RECORD_UNIT_DIR))


def _ship_previous_live_stamp(data_dir, stamp):
    directory = Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR
    try:
        files = [one for one in directory.glob('*.json') if one.is_file()]
    except OSError:
        return ''
    files.sort(key=lambda one: one.stat().st_mtime, reverse=True)
    for path in files:
        got = _ship_read_release(path)
        if not got or got.get('stamp') == stamp:
            continue
        if str(got.get('result') or '') == 'live':
            return str(got.get('stamp') or path.stem)
    return ''


def _ship_after_mark(data_dir, payload, step):
    """Record one finished after-switch step on the release list, so a resume skips only it."""
    if not isinstance(payload, dict) or not payload.get('stamp'):
        return
    progress = payload.get('after_switch')
    if not isinstance(progress, dict):
        progress = {}
        payload['after_switch'] = progress
    if progress.get(step) is True:
        return
    progress[step] = True
    _ship_write_release(data_dir, payload)


def _ship_release_fail(res, log, step, started, message, reason='release_failed'):
    deploy_integrate_shared_row(res, step, started, 'failed', message, reason=reason, error=message)
    res['error'] = message
    return False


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
    service_limit = _ship_timeout(profile, 'service')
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
    unit_dir = _ship_unit_dir()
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
    snapshot = _ship_stored_services(payload).get('snapshot')
    if not isinstance(snapshot, dict):
        return 'no service snapshot stored; units were not restored'
    timeout = _ship_timeout(profile, 'service')
    unit_dir = _ship_unit_dir()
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


def _ship_listen_inodes(port):
    """Socket inodes listening on `port`, or None when `/proc/net` cannot be read."""
    inodes = set()
    for name in ('tcp', 'tcp6'):
        try:
            lines = Path(f'/proc/net/{name}').read_text(encoding='utf-8').splitlines()
        except OSError:
            return None
        for line in lines[1:]:
            parts = line.split()
            if len(parts) < 10 or parts[3] != '0A':          # 0A = LISTEN
                continue
            try:
                remote_port = int(parts[1].rsplit(':', 1)[1], 16)
            except (IndexError, ValueError):
                continue
            if remote_port == port:
                inodes.add(parts[9])
    return inodes


def _ship_socket_owners(inodes):
    """PIDs holding one of the listening sockets, or None when `/proc` cannot be read."""
    owners = set()
    try:
        names = os.listdir('/proc')
    except OSError:
        return None
    for name in names:
        if not name.isdigit():
            continue
        fd_dir = Path(f'/proc/{name}/fd')
        try:
            entries = list(fd_dir.iterdir())
        except OSError:
            continue
        for one in entries:
            try:
                target = os.readlink(one)
            except OSError:
                continue
            if target.startswith('socket:[') and target[8:-1] in inodes:
                owners.add(int(name))
    return owners


def _ship_pid_tree(root_pid):
    """The root PID and its descendants from `/proc/*/stat` parent links."""
    try:
        parents = {}
        for name in os.listdir('/proc'):
            if not name.isdigit():
                continue
            try:
                stat = Path(f'/proc/{name}/stat').read_text(encoding='utf-8')
                parents[int(name)] = int(stat.rsplit(')', 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue
    except OSError:
        return None
    tree, frontier = {root_pid}, [root_pid]
    while frontier:
        next_frontier = []
        for pid in frontier:
            for child, parent in parents.items():
                if parent == pid and child not in tree:
                    tree.add(child)
                    next_frontier.append(child)
        frontier = next_frontier
    return tree


def _ship_socket_owner_error(record, main_pid, runtime_bin=''):
    """'' when the listening socket belongs to the unit's process tree; an error or '' otherwise.

    The health answer alone can come from a foreign process on the same port: the unit must
    be active, its MainPID must be a real process running from the current venv's bin, and
    a socket on the port must be held by that process or one of its children. An unreadable
    `/proc`, or a MainPID that is not a service process from this venv, keeps the health
    answer: the unit state and the answer are then all the evidence there is.
    """
    try:
        pid = int(main_pid)
    except (TypeError, ValueError):
        return ''
    if not (Path(f'/proc/{pid}').is_dir()):
        return ''                                            # a fake MainPID: health already answered
    if runtime_bin:
        try:
            argv = [os.fsdecode(part) for part in
                    Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0') if part]
        except OSError:
            return ''
        # A console script starts through its `#!` line, which names the generation folder,
        # while the runtime path goes through the `current` link: both are this venv.
        homes = {os.path.abspath(runtime_bin), os.path.realpath(runtime_bin)}
        if argv and os.path.dirname(os.path.abspath(argv[0])) not in homes:
            return ''                                        # not a process from this venv
    inodes = _ship_listen_inodes(record.port)
    if not inodes:
        return ''
    owners = _ship_socket_owners(inodes)
    if not owners:
        return ''
    tree = _ship_pid_tree(pid)
    if tree is None or tree & owners:
        return ''
    return (f'service {record.name}: the socket on port {record.port} belongs to '
            f'pid(s) {sorted(owners)}, not to the unit process {pid} — a foreign process '
            'answers the health check')


def _ship_service_live(records, payload, data_dir, profile, main=None, log=None):
    """Check live services: health, timers, or the same main PID twice; returns `(error, still)`."""
    service_limit = _ship_timeout(profile, 'service')
    packages = payload.get('packages') or []
    previous_packages = []
    previous_stamp = str(payload.get('previous') or '')
    if previous_stamp:
        previous = _ship_read_release(
            Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json')
        if previous:
            previous_packages = previous.get('packages') or []
    env_python = _ship_current_python(data_dir)
    runtime_bin = str(Path(env_python).parent)
    still = []
    for record in records:
        expected = _ship_service_version(record, packages)
        if record.schedule:
            fields, error = _ship_unit_show(
                f'{record.name}.timer', main or Path.cwd(), log, service_limit)
            if error:
                return error, still
            enabled = str(fields.get('UnitFileState') or '')
            active = str(fields.get('ActiveState') or '')
            if enabled not in ('enabled', 'enabled-runtime') or active != 'active':
                return (f'service {record.name}: timer is not enabled and active '
                        f'(enabled={enabled or "no"}, active={active or "no"})'), still
            service_fields, error = _ship_unit_show(
                f'{record.name}.service', main or Path.cwd(), log, service_limit)
            if error:
                return error, still
            exec_start = str(service_fields.get('ExecStart') or '')
            if runtime_bin not in exec_start:
                return (f'service {record.name}: unit ExecStart does not point into '
                        f'{runtime_bin}'), still
            continue
        if record.port:
            if not expected:
                return f'service {record.name}: no release package version to compare', still
            old_expected = ''
            if not record.may_restart and previous_packages:
                old_expected = _ship_service_version(record, previous_packages)
            deadline = time.monotonic() + service_limit
            error, old = _ship_service_wait(
                record, expected, deadline, old_expected=old_expected)
            if error:
                return error, still
            if old:
                still.append(f'{record.name}.service')
            fields, unit_error = _ship_unit_show(
                f'{record.name}.service', main or Path.cwd(), log, service_limit)
            if unit_error:
                return unit_error, still
            if str(fields.get('ActiveState') or '') != 'active':
                return (f'service {record.name}: unit is not active '
                        f'({fields.get("ActiveState") or "unknown"})'), still
            main_pid = str(fields.get('MainPID') or '')
            if not main_pid or main_pid == '0':
                return f'service {record.name}: unit has no MainPID', still
            socket_error = _ship_socket_owner_error(record, main_pid, runtime_bin)
            if socket_error:
                return socket_error, still
            continue
        first, error = _ship_unit_show(
            f'{record.name}.service', main or Path.cwd(), log, service_limit)
        if error:
            return error, still
        if str(first.get('ActiveState') or '') != 'active':
            return (f'service {record.name}: unit is not active '
                    f'({first.get("ActiveState") or "unknown"})'), still
        first_pid = str(first.get('MainPID') or '')
        if not first_pid or first_pid == '0':
            return f'service {record.name}: unit has no MainPID', still
        time.sleep(1.0)
        second, error = _ship_unit_show(
            f'{record.name}.service', main or Path.cwd(), log, service_limit)
        if error:
            return error, still
        second_pid = str(second.get('MainPID') or '')
        if str(second.get('ActiveState') or '') != 'active' or second_pid != first_pid:
            return (f'service {record.name}: main PID changed between reads '
                    f'({first_pid} -> {second_pid or "none"})'), still
    return '', still


def _ship_environment_probe(env_python, main, profile, post_switch=False):
    timeout = _ship_timeout(profile, 'check')
    probe = {'ok': None, 'detail': 'no environment interpreter to probe'}
    started = time.monotonic()
    if env_python:
        try:
            result = claude_plugin_venv_probe(env_python, timeout=timeout, isolated=True)
        except Exception as bad:                     # noqa: BLE001 — probe failure is evidence
            result = (False, str(bad) or type(bad).__name__)
        if isinstance(result, dict):
            probe = result
        elif isinstance(result, (tuple, list)) and len(result) >= 2:
            probe = {'ok': bool(result[0]), 'detail': str(result[1] or '')}
        else:
            probe = {'ok': bool(result), 'detail': ''}
    if probe.get('ok') is False:
        return f'check {"after switch" if post_switch else "before switch"} failed: ' + (
            probe.get('detail') or 'environment probe reported red')
    if env_python and time.monotonic() - started > timeout:
        return (f'check {"after switch" if post_switch else "before switch"} timed out '
                f'after {timeout:g} s: the environment probe answered too late')
    return ''


def _ship_check_environment(env_python, payload, profile, main, log=None):
    error = _ship_environment_probe(env_python, main, profile)
    if error:
        return error, []
    records, error = _ship_service_discover(
        env_python, _ship_timeout(profile, 'service'), log)
    if error:
        return error, []
    return _ship_service_precheck(records, payload, env_python, main, profile, log), records


_SHIP_LAUNCHER_PROBE = (
    "import json, sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from claude_plugin import claude_plugin_launcher\n"
    "print(json.dumps({'ok': bool(claude_plugin_launcher.claude_plugin_launcher_python_ready(sys.argv[2]))}))\n"
)


def _ship_installed_launcher_check(env_python, claude_home, profile, log=None):
    """Prove every installed plugin copy's launcher answers from the new environment.

    Publish goes last, so for a moment the old copies run on the new environment; the
    check must catch a copy that does not before `current` moves. Returns an error or ''.
    """
    if not env_python:
        return 'no environment interpreter to answer the installed launchers'
    home = Path(claude_home) if claude_home else Path(
        os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude'))
    try:
        registry = deploy_plugin_registry_file(home)
    except Exception as bad:                         # noqa: BLE001 — a registry read is evidence
        return (f'installed plugin registry unreadable: {bad}; the machine is still on the '
                f'previous environment; next: fix the registry and re-run the release')
    roots = []
    if registry is not None:
        try:
            with open(registry, encoding='utf-8') as handle:
                data = json.load(handle)
        except (OSError, ValueError) as bad:
            return (f'installed plugin registry unreadable: {bad}; the machine is still on the '
                    f'previous environment; next: fix the registry and re-run the release')
        plugins = data.get('plugins') if isinstance(data, dict) else None
        if not isinstance(plugins, dict):
            return (f'installed plugin registry {registry} has no plugins table; the machine '
                    f'is still on the previous environment; next: fix the registry and re-run the release')
        for key in sorted(plugins):
            raw = plugins[key]
            raw = [raw] if isinstance(raw, dict) else raw if isinstance(raw, list) else []
            for entry in raw:
                if not isinstance(entry, dict):
                    continue
                install = str(entry.get('installPath') or '').strip()
                if not install or install in roots:
                    continue
                if (Path(install) / 'scripts' / 'claude_plugin' /
                        'claude_plugin_launcher.py').is_file():
                    roots.append(install)
    for root in roots:
        done = deploy_integrate_shared_run(
            [env_python, '-c', _SHIP_LAUNCHER_PROBE, str(Path(root) / 'scripts'), env_python],
            cwd=root, env=deploy_profile_env(), timeout=_ship_timeout(profile, 'check'),
            log=log, display=f'installed launcher {root}')
        lines = [one for one in (done.get('out') or '').splitlines() if one.strip()]
        try:
            got = json.loads(lines[-1]) if lines else None
        except ValueError:
            got = None
        if isinstance(got, dict) and 'ok' in got and not got['ok']:
            return (f'installed plugin copy {root} launcher does not answer from the new '
                    f'environment; the machine is still on the previous environment; '
                    f'next: fix the copy and re-run the release')
        if isinstance(got, dict) and 'ok' in got:
            continue
        # An exit code 0 with no answer is not a pass: the launcher must print the JSON.
        return (f'installed plugin copy {root} launcher gave no answer (rc {done["rc"]}); '
                f'the machine is still on the previous environment; '
                f'next: fix the copy and re-run the release')


def _ship_check_detail(env_python, records, package_result=None):
    bits = []
    if env_python:
        bits.append(f'python {env_python}')
    if records:
        bits.append('services: ' + ', '.join(record.name for record in records))
    if package_result:
        passed = package_result.get('checks') or []
        proved = package_result.get('data') or []
        if passed:
            bits.append('package checks: ' + ', '.join(passed))
        if proved:
            bits.append('data: ' + ', '.join(proved))
        missing = package_result.get('no_baseline') or []
        if missing:
            bits.append('no baseline yet: ' + ', '.join(missing))
        bits.append(f'package check {float(package_result.get("sec") or 0):.2f} s')
    return '; '.join(bits) or 'environment checked'


def _ship_after_release_next(records):
    """The person-run after_release steps declared by services, in discovery order."""
    seen = []
    for record in records or []:
        text = str(getattr(record, 'after_release', '') or '').strip()
        if text and text not in seen:
            seen.append(text)
    return '; '.join(seen)


def _ship_after_switch(res, log, main, head, profile, data_dir, claude_home, dry_run=False,
                       skip_rows=(), payload=None):
    """Restart, live check, then publish last: a red live check rolls back before any copy moves.

    Returns 'ok', 'publish_failed' (the machine runs the new release, one copy is still old,
    `--resume` finishes only the publish) or 'failed' (the caller rolls back). Dry runs: True.
    """
    for step in ('restart', 'live_check', 'publish'):
        if step in skip_rows:
            deploy_integrate_shared_row(res, step, time.monotonic(), 'skipped',
                                        'already done for this release', reason='already_done')
    records = None
    if _ship_stored_services(payload):
        try:
            records = _ship_records(_ship_stored_services(payload).get('records'))
        except (TypeError, ValueError):
            records = None
    if 'restart' not in skip_rows:
        row, records = _ship_restart_step(res, log, main, profile, data_dir, dry_run, payload)
        if row['result'] == 'failed':
            res['error'] = row.get('error') or row['detail']
            return 'failed'
        if not dry_run:
            _ship_after_mark(data_dir, payload, 'restart')
    else:
        if records is None:
            records, _error = _ship_service_discover(
                _ship_current_python(data_dir), _ship_timeout(profile, 'service'), log)
    if dry_run:
        deploy_integrate_shared_row(res, 'live_check', time.monotonic(), 'skipped',
                                    'check the live environment and service health', reason='dry-run')
        row = _ship_publish_step(res, log, main, head, claude_home, dry_run, profile)
        if not res.get('next'):
            res['next'] = _ship_after_release_next(records or [])
        return True
    if 'live_check' in skip_rows:
        pass
    else:
        started = time.monotonic()
        env_python = _ship_current_python(data_dir)
        error = _ship_environment_probe(env_python, main, profile, post_switch=True)
        if not error:
            error = _ship_service_live(
                records or [], payload or res.get('release') or {}, data_dir, profile, main, log)
        if isinstance(error, tuple):
            error, still = error
        else:
            still = []
        if error:
            res['error'] = error
            deploy_integrate_shared_row(res, 'live_check', started, 'failed', error,
                                        reason='live_check_red', error=error)
            return 'failed'
        detail = _ship_check_detail(env_python, records or [])
        if still:
            detail += '; still old: ' + ', '.join(still)
        deploy_integrate_shared_row(res, 'live_check', started, 'ok', detail, reason='')
        _ship_after_mark(data_dir, payload, 'live_check')
    if 'publish' in skip_rows:
        res['next'] = _ship_after_release_next(records or [])
        return 'ok'
    row = _ship_publish_step(res, log, main, head, claude_home, dry_run, profile)
    if row['result'] == 'failed':
        res['error'] = row.get('error') or row['detail']
        res['next'] = (f'cct deploy_.deploy_ship {main} --resume' if main
                       else 'cct deploy_.deploy_ship <repo> --resume')
        return 'publish_failed'
    _ship_after_mark(data_dir, payload, 'publish')
    res['next'] = _ship_after_release_next(records or [])
    return 'ok'


def _ship_current_python(data_dir):
    try:
        return str(claude_plugin_venv_python_path(str(data_dir)))
    except Exception:                                # noqa: BLE001 — empty means no probe target
        data = Path(data_dir)
        current = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK / 'bin' / 'python'
        if current.exists():
            return str(current)
        legacy = data / 'venv' / 'bin' / 'python'
        return str(legacy if legacy.exists() else current)


def _ship_service_apply(res, log, main, profile, data_dir, payload=None):
    """Remove superseded units, install records, restart permitted services and timers.

    A restarted service must change systemd's MainPID and ExecMainStartTimestampMonotonic.
    """
    env_python = _ship_current_python(data_dir)
    timeout = _ship_timeout(profile, 'service')
    stored = _ship_stored_services(payload)
    records, previous_records = [], []
    if isinstance(stored.get('records'), list):
        try:
            records = _ship_records(stored.get('records'))
            previous_records = _ship_records(stored.get('previous_records'))
        except (TypeError, ValueError) as bad:
            return [], f'service record is invalid: {bad}'
    else:
        records, error = _ship_service_discover(env_python, timeout, log)
        if error:
            return [], error
    runtime = Path(env_python).parent.parent
    unit_dir = _ship_unit_dir()
    snapshot = stored.get('snapshot') if isinstance(stored.get('snapshot'), dict) else {}
    replaced_units, removed_units = _ship_units_leaving(records, previous_records)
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
        reload_error = _ship_systemctl_run(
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
                error = _ship_systemctl_run(
                    res, log, main, ['systemctl', '--user', 'restart', unit], timeout)
                if error:
                    return records, f'restart of {unit} failed: {error}'
            continue
        if not record.may_restart:
            continue
        unit = f'{record.name}.service'
        before, before_error = _ship_unit_show(unit, main, log, timeout)
        error = _ship_systemctl_run(
            res, log, main, ['systemctl', '--user', 'restart', unit], timeout)
        if error:
            if 'timed out after' in error:
                return records, f'restart of {unit} timed out after {timeout:g} s'
            return records, f'restart of {unit} failed: {error}'
        if before_error:
            return records, before_error
        after, error = _ship_unit_show(unit, main, log, timeout)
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


def _ship_restart_step(res, log, main, profile, data_dir, dry_run, payload=None):
    started = time.monotonic()
    if dry_run:
        return deploy_integrate_shared_row(
            res, 'restart', started, 'skipped',
            'install changed service units and restart services with may_restart',
            reason='dry-run'), None
    records, error = _ship_service_apply(res, log, main, profile, data_dir, payload)
    if error:
        reason = ('service_records_failed' if error.startswith(('service record', 'no environment'))
                  else 'restart_timeout' if 'timed out' in error else 'restart_failed')
        return deploy_integrate_shared_row(
            res, 'restart', started, 'failed', error, reason=reason, error=error), records
    try:
        previous_records = _ship_records(_ship_stored_services(payload).get('previous_records'))
    except (TypeError, ValueError):
        previous_records = []
    replaced, removed = _ship_units_leaving(records, previous_records)
    if not records and not removed:
        return deploy_integrate_shared_row(
            res, 'restart', started, 'skipped',
            'no services declared by the packages', reason='not_declared'), []
    still = [f'{record.name}.service' for record in records
             if not record.may_restart and not record.schedule]
    restartable = [record for record in records if record.may_restart and not record.schedule]
    timers = [record for record in records if record.schedule]
    detail = f'{len(restartable)} service(s) restarted'
    if timers:
        detail += f'; {len(timers)} timer(s) managed'
    if replaced:
        detail += f'; replaced: {", ".join(replaced)}'
    if removed:
        detail += f'; removed: {", ".join(removed)}'
    if still:
        detail += f'; still old (may not restart): {", ".join(still)}'
    return deploy_integrate_shared_row(res, 'restart', started, 'ok', detail, reason=''), records


def _ship_plugin_state(main, claude_home=None):
    if not main:
        return {}
    try:
        identity = deploy_plugin_identity(main)
    except Exception:                                # noqa: BLE001 — rollback still reports the rest
        return {}
    if not identity.get('plugin_repo'):
        return {}
    key = str(identity.get('key') or '')
    if not key:
        return {}
    try:
        info = deploy_plugin_installed_info(main, claude_home)
    except Exception:                                # noqa: BLE001 — report the plugin key only
        return {'key': key, 'installed': False, 'version': '', 'commit': ''}
    return {'key': key, 'installed': bool(info.get('installed')),
            'version': str(info.get('version') or ''),
            'commit': str(info.get('commit') or '')}


def _ship_plugin_rollback_note(main, claude_home, env_stamp):
    got = _ship_plugin_state(main, claude_home)
    if not got:
        return ''
    key = got['key']
    if not got.get('installed'):
        return f'plugin {key} is not installed; environment current is {env_stamp}'
    parts = []
    if got.get('version'):
        parts.append(f'version {got["version"]}')
    if got.get('commit'):
        parts.append(f'commit {got["commit"][:12]}')
    installed = ' and '.join(parts) or 'an unknown version'
    return (f'plugin {key} stays at {installed} (not downgraded) while environment '
            f'current is {env_stamp}')


def _ship_release_event(main, action, payload, previous, result, steps=()):
    """One `deploy.release` row per package of a finished ship action: switch or rollback.

    Search: journal deploy release event, switch rollback release row.

    `previous` is the previous release payload (or None); version_from is the same package
    there, '' when there is no previous release. A payload without packages writes nothing.
    `steps` are the step rows of this run: their seconds stand in every row as one sum; the landing
    has a record of its own.
    """
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    previous_packages = {str(one.get('name') or ''): str(one.get('version') or '')
                         for one in ((previous or {}).get('packages') or [])
                         if isinstance(one, dict)}
    seconds = round(sum(float(one.get('sec') or 0) for one in steps if one.get('step') != 'integrate'), 2)
    for one in payload.get('packages') or []:
        if not isinstance(one, dict) or not one.get('name'):
            continue
        clacoto_journal_append('deploy.release', {
            'repo': Path(main).name if main else '', 'action': action,
            'package': str(one['name']),
            'version_from': previous_packages.get(str(one['name']), ''),
            'version_to': str(one.get('version') or ''), 'result': result,
            **({'seconds': seconds} if seconds else {})},
            cwd=str(main) if main else '')


def _ship_release_rollback(res, log, main, data_dir, payload, claude_home, previous, reason,
                           profile=None):
    started = time.monotonic()
    if not previous:
        message = f'rollback impossible: there is no previous release ({reason})'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(res, 'rollback', started, 'failed', message,
                                    reason='rollback_unavailable', error=message)
        res['error'] = message
        return False
    try:
        switched = claude_plugin_venv_release_switch(str(data_dir), previous)
    except Exception as bad:                         # noqa: BLE001 — rollback switch failure is a row
        switched = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(switched, dict):
        switched = {'ok': bool(switched)}
    if switched.get('ok') is not True:
        message = f'rollback switch to {previous} failed: {switched.get("error") or reason}'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(res, 'rollback', started, 'failed', message,
                                    reason='rollback_failed', error=message)
        res['error'] = message
        return False
    restore_error = _ship_service_restore_snapshot(
        res, log, main, data_dir, payload, profile or {})
    note = _ship_plugin_rollback_note(main, claude_home, previous)
    rolled_back = f'rolled back to {previous}: {reason}'
    if note:
        rolled_back += f'; {note}'
    message = rolled_back
    if restore_error:
        message += f'; after rollback: {restore_error}'
    _ship_release_mark(data_dir, payload, 'rolled_back', message)
    res['release'].update(result='rolled_back')
    _ship_release_event(main, 'rollback', payload,
                        _ship_read_release(Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR
                                           / f'{previous}.json'), 'rolled_back')
    deploy_integrate_shared_row(res, 'rollback', started, 'ok', rolled_back, reason='rolled_back')
    if restore_error:
        deploy_integrate_shared_row(res, 'rollback_restore', started, 'failed',
                                    f'after rollback: {restore_error}',
                                    reason='rollback_restore_failed',
                                    error=restore_error, tail=restore_error)
    res['error'] = message
    return False


def _ship_release_dry_run(res, log, main, profile, data_dir, claude_home, payload, roots,
                          release_path, target_rows, update, service_roots=None):
    res['release'].setdefault('result', payload.get('result') or 'planned')
    res['commands'].append(f'# write release list {release_path}')
    deploy_integrate_shared_row(res, 'release_list', time.monotonic(), 'skipped',
                                f'{payload["stamp"]} -> {release_path}', reason='dry-run')
    range_error = _ship_check_ranges(roots, payload.get('packages') or [])
    if range_error:
        deploy_integrate_shared_row(res, 'build', time.monotonic(), 'failed', range_error,
                                    reason='range_excluded', error=range_error)
        res['error'] = range_error
        return False
    deploy_integrate_shared_row(
        res, 'build', time.monotonic(), 'skipped',
        f'build release environment beside current: {payload["stamp"]}', reason='dry-run')
    deploy_integrate_shared_row(
        res, 'check', time.monotonic(), 'skipped',
        f'check new environment for {payload["stamp"]}', reason='dry-run')
    deploy_integrate_shared_row(
        res, 'switch', time.monotonic(), 'skipped', f'current -> {payload["stamp"]}',
        reason='dry-run')
    plan, plan_error = _ship_dry_run_unit_plan(payload, service_roots or list(roots or []),
                                               data_dir, main)
    if plan:
        res['commands'].append(
            '# service units: write ' + (', '.join(plan['write']) or 'none') +
            '; replace ' + (', '.join(plan['replace']) or 'none') +
            '; remove ' + (', '.join(plan['remove']) or 'none') +
            '; restart ' + (', '.join(plan['restart']) or 'none'))
        if plan.get('next'):
            res['next'] = '; '.join(plan['next'])
    if plan_error:
        res['commands'].append(f'# service records unreadable: {plan_error}')
    return _ship_after_switch(res, log, main, '', profile, data_dir, claude_home,
                              dry_run=True, payload=payload)


def _ship_service_record_source(path):
    """Read ServiceRecord calls from one service_/service.py without importing it."""
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError) as bad:
        return None, str(bad)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else \
            func.attr if isinstance(func, ast.Attribute) else ''
        if name != 'ServiceRecord':
            continue
        fields = {}
        try:
            for keyword in node.keywords:
                if keyword.arg is None:
                    raise ValueError('**kwargs is not readable statically')
                fields[keyword.arg] = ast.literal_eval(keyword.value)
        except (ValueError, SyntaxError) as bad:
            return None, f'{path}: {bad}'
        found.append(fields)
    if not found:
        return None, f'{path}: no ServiceRecord declaration'
    return found, ''


def _ship_dry_run_unit_plan(payload, roots, data_dir, main):
    """Name units a dry run would write, replace, remove and restart, read from package sources."""
    records = []
    errors = []
    seen = set()
    candidates = list(roots or [])
    if main:
        candidates.insert(0, Path(main))
    for root in candidates:
        root = Path(root)
        if not root.exists() or str(root) in seen:
            continue
        seen.add(str(root))
        files = list(root.glob('*/service_/service.py')) + list(root.glob('service_/service.py'))
        for path in sorted(set(files)):
            found, error = _ship_service_record_source(path)
            if error:
                errors.append(error)
                continue
            records.extend(found)
    write, replace, restart = [], [], []
    previous = []
    previous_stamp = str(payload.get('previous') or '')
    if not previous_stamp:
        previous_stamp = _ship_previous_live_stamp(data_dir, str(payload.get('stamp') or ''))
    if previous_stamp:
        previous_payload = _ship_read_release(
            Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json')
        stored = previous_payload.get('services') if isinstance(previous_payload, dict) else None
        if isinstance(stored, dict):
            previous = [one for one in stored.get('records') or [] if isinstance(one, dict)]
    previous_by_name = {str(one.get('name') or ''): one for one in previous}
    new_units = set()
    for record in records:
        name = str(record.get('name') or '')
        if not name:
            continue
        service = f'{name}.service'
        timer = f'{name}.timer'
        new_units.add(service)
        if record.get('schedule'):
            new_units.add(timer)
        if service not in write:
            write.append(service)
        if record.get('schedule') and timer not in write:
            write.append(timer)
        for unit in record.get('replaces') or []:
            if unit not in replace:
                replace.append(unit)
        old = previous_by_name.get(name)
        if record.get('schedule'):
            changed_timer = old is None or old.get('schedule') != record.get('schedule') \
                or old.get('description') != record.get('description')
            if changed_timer and timer not in restart:
                restart.append(timer)
        elif record.get('may_restart', True) and service not in restart:
            restart.append(service)
    remove = []
    old_units = set()
    for record in previous:
        name = str(record.get('name') or '')
        if not name:
            continue
        old_units.add(f'{name}.service')
        if record.get('schedule'):
            old_units.add(f'{name}.timer')
    for unit in sorted(old_units - new_units - set(replace)):
        remove.append(unit)
    after = []
    for record in records:
        text = str(record.get('after_release') or '').strip()
        if text and text not in after:
            after.append(text)
    return {'write': write, 'replace': replace, 'remove': remove, 'restart': restart,
            'next': after}, '; '.join(errors)


def _ship_publish_fail(res, started, message, reason):
    return deploy_integrate_shared_row(res, 'publish', started, 'failed', message,
                                       reason=reason, error=message)


def _ship_publish_step(res, log, main, head, claude_home, dry_run, profile=None):
    started = time.monotonic()
    if not main:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            'no repository: the package copies were updated by the caller', reason='no_repo')
    identity = deploy_plugin_identity(main)
    if not identity['plugin_repo']:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            'not a plugin repo (no .claude-plugin/plugin.json)', reason='not_plugin')
    key = identity['key']
    info = deploy_plugin_installed_info(main, claude_home)
    if not info['installed']:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            info['error'] or f'{key} is not installed under {info["home"]}', reason='not_installed')
    target = info['commit']
    if target and target == head:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            f'{key} installed at {head[:12]}', reason='already_installed')
    if not target and info['version'] and info['version'] == identity['version']:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            f'{key} installed at version {info["version"]}', reason='already_installed')
    commands = [['claude', 'plugin', 'marketplace', 'update', identity['marketplace']],
                ['claude', 'plugin', 'update', key]]
    if dry_run:
        for argv in commands:
            res['commands'].append(shlex.join(argv))
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            '; '.join(shlex.join(one) for one in commands), reason='dry-run')
    env = dict(os.environ)
    for argv in commands:
        done = deploy_integrate_shared_run(
            argv, cwd=main, env=env, log=log, timeout=_ship_timeout(profile or {}, 'publish'))
        if done['timeout']:
            return _ship_publish_fail(
                res, started, f'{key}: {shlex.join(argv)}: '
                f'{deploy_integrate_shared_tail(done["out"], 1)}', 'publish_timeout')
        if done['rc'] != 0:
            what = 'marketplace update' if argv[2] == 'marketplace' else 'plugin update'
            return deploy_integrate_shared_row(
                res, 'publish', started, 'failed',
                f'{key}: claude plugin {what} failed (rc {done["rc"]}): '
                f'{deploy_integrate_shared_tail(done["out"], 1)}',
                reason='plugin_update_failed', error=f'{key}: claude plugin {what} failed',
                tail=deploy_integrate_shared_tail(done['out']))
    after = deploy_plugin_installed_info(main, claude_home)
    if not after['installed']:
        return _ship_publish_fail(
            res, started, f'{key} is not installed after the update', 'plugin_verify_failed')
    if after['commit']:
        if after['commit'] != head:
            return _ship_publish_fail(
                res, started, f'{key} installed commit {after["commit"][:12]} != local default '
                f'{head[:12]} after update', 'plugin_stale')
        detail = f'{key} installed at commit {after["commit"][:12]}'
    elif after['version']:
        if identity['version'] and after['version'] != identity['version']:
            return _ship_publish_fail(
                res, started, f'{key} installed version {after["version"]} != manifest '
                f'{identity["version"]} after update', 'plugin_stale')
        detail = f'{key} installed at version {after["version"]}'
    else:
        return _ship_publish_fail(
            res, started, f'{key} installed entry reports neither a commit nor a version',
            'plugin_verify_failed')
    report = deploy_plugin_cache_sweep(claude_home=after['home'], apply=False)
    if report.get('dropped'):
        detail += (f'; plugin cache has {len(report["dropped"])} old version(s) — '
                   'move them to the trash by hand: cct deploy_.deploy_plugin_cache --apply')
    return deploy_integrate_shared_row(res, 'publish', started, 'ok', detail, reason='')


def _ship_cleanup_generations(data_dir, payload, log, res=None):
    started = time.monotonic()
    try:
        report = claude_plugin_venv_release_cleanup(
            str(data_dir), previous=str(payload.get('previous') or ''))
    except Exception as bad:                         # noqa: BLE001 — cleanup never turns a green release red
        report = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if report.get('ok') is not True:
        message = f'skipped: {report.get("error") or "unknown"}'
        log.write(f'# release cleanup {message}')
        if res is not None:
            deploy_integrate_shared_row(
                res, 'cleanup', started, 'skipped', message, reason='cleanup_skipped')
        return report
    old = list(report.get('old') or [])
    sizes = report.get('sizes') if isinstance(report.get('sizes'), dict) else {}
    names = ', '.join(f'{name} ({sizes.get(name, 0)} bytes)' for name in old)
    line = str(report.get('line') or '')
    log.write('# release cleanup kept: ' + ', '.join(report.get('kept') or []))
    if old:
        log.write('# release cleanup old: ' + names)
        if line:
            log.write('# release cleanup: ' + line)
    else:
        log.write('# release cleanup: no old plugin environments')
    if res is not None:
        detail = (f'old: {names}; {line}' if old else 'no old plugin environments')
        deploy_integrate_shared_row(res, 'cleanup', started, 'ok', detail, reason='')
    return report


def _ship_release_flow(res, log, main, head, profile, data_dir, claude_home, update, dry_run):
    started = time.monotonic()
    roots = _ship_package_roots(main) if main else []
    try:
        if dry_run:
            return _ship_flow_dry(res, log, main, profile, data_dir, claude_home, update, roots)
        lock_handle, lock_path = _ship_release_lock_acquire(data_dir, main, res)
        if lock_handle is None:
            deploy_integrate_shared_row(
                res, 'lock', started, 'failed',
                f'another release is running: {lock_path}', reason='release_locked',
                error=str(lock_path))
            res['error'] = f'another release is running: {lock_path}'
            return False
        res['lock'] = str(lock_path)
        try:
            return _ship_flow_locked(
                res, log, main, head, profile, data_dir, claude_home, update, roots,
                lock_handle=lock_handle)
        finally:
            _ship_lock_release(lock_handle)
    except Exception as bad:                         # noqa: BLE001 — release failure is a row
        message = str(bad) or type(bad).__name__
        res['error'] = message
        res['tail'] = deploy_integrate_shared_tail(f'{type(bad).__name__}: {bad}')
        if not any(one['result'] == 'failed' for one in res['steps']):
            deploy_integrate_shared_row(
                res, 'release', started, 'failed', message, reason='release_error',
                error=message, tail=res['tail'])
        log.write(f'FAILED release: {message}')
        return False


def _ship_pinned_library_skip(res, log, main, head, prepared):
    """End green when an installed consumer pins this library at another revision.

    The library itself is already pushed and checked; building or switching the shared
    environment now would leave that consumer on a library it was not built for. The
    consumer's own release takes the library revision it pins.
    """
    conflicts = _ship_pinned_consumer_conflicts(
        main, head, prepared.get('roots') or {}, prepared.get('merged') or [])
    if not conflicts:
        return False
    line = _ship_pinned_library_line(main, head, conflicts)
    res['next'] = line
    res['pinned_library'] = conflicts
    log.write(f'# library pinned by an installed consumer: {line}')
    return True


def _ship_flow_dry(res, log, main, profile, data_dir, claude_home, update, roots):
    started = time.monotonic()
    prepared = _ship_release_prepare(data_dir, main, res.get('head', ''), claude_home, update)
    if not prepared['merged']:
        return _ship_release_fail(
            res, log, 'release_list', started,
            'no packages in the release list and no repository to update', reason='release_empty')
    if _ship_pinned_library_skip(res, log, main, res.get('head', ''), prepared):
        return True
    payload = prepared['payload']
    res['release'] = {'stamp': prepared['stamp'], 'path': str(prepared['release_path']),
                      'result': payload.get('result', ''), 'state': prepared['state'],
                      'packages': prepared['merged']}
    if prepared.get('locked_error'):
        return _ship_release_fail(res, log, 'release_list', started,
                                  prepared['locked_error'], reason='locked_conflict')
    service_roots = list(roots or [])
    service_roots.extend(str(one) for one in (prepared.get('roots') or {}).values())
    return _ship_release_dry_run(
        res, log, main, profile, data_dir, claude_home, payload, roots,
        prepared['release_path'], prepared['target_rows'], update, service_roots)


def _ship_flow_locked(res, log, main, head, profile, data_dir, claude_home, update, roots,
                      lock_handle=None):
    started = time.monotonic()
    prepared = _ship_release_prepare(data_dir, main, head, claude_home, update)
    if not prepared['merged']:
        return _ship_release_fail(
            res, log, 'release_list', started,
            'no packages in the release list and no repository to update', reason='release_empty')
    if _ship_pinned_library_skip(res, log, main, head, prepared):
        return True
    payload, stamp = prepared['payload'], prepared['stamp']
    release_path, existing = prepared['release_path'], prepared['existing']
    previous_stamp, state = prepared['previous_stamp'], prepared['state']
    merged = prepared['merged']
    res['release'] = {'stamp': stamp, 'path': str(release_path),
                      'result': payload.get('result', ''), 'state': state, 'packages': merged}
    if state == 'live':
        for step in ('release_list', 'build', 'check', 'switch'):
            deploy_integrate_shared_row(res, step, time.monotonic(), 'skipped',
                                        f'release {stamp} is already live', reason='already_live')
        _ship_after_switch(
            res, log, main, head, profile, data_dir, claude_home,
            dry_run=False, skip_rows=('publish', 'restart', 'live_check'), payload=payload)
        _ship_cleanup_generations(data_dir, payload, log, res)
        return True
    if state == 'after_switch':
        for step in ('release_list', 'build', 'check', 'switch'):
            deploy_integrate_shared_row(
                res, step, time.monotonic(), 'skipped',
                f'current already points at {stamp}; continue after the switch',
                reason='resume_after_switch')
        progress = payload.get('after_switch')
        skip = tuple(step for step in ('restart', 'live_check', 'publish')
                     if isinstance(progress, dict) and progress.get(step) is True)
        outcome = _ship_after_switch(res, log, main, head, profile, data_dir, claude_home,
                                     dry_run=False, skip_rows=skip, payload=payload)
        if outcome == 'ok':
            _ship_release_mark(data_dir, payload, 'live', '')
            res['release'].update(result='live')
            _ship_cleanup_generations(data_dir, payload, log, res)
            return True
        if outcome == 'publish_failed':
            res['release'].update(result='checked')
            return False
        rollback_stamp = (str(payload.get('previous') or '') or
                          _ship_previous_live_stamp(data_dir, stamp))
        _ship_release_rollback(
            res, log, main, data_dir, payload, claude_home,
            rollback_stamp, 'post-switch step failed', profile)
        return False
    if state == 'from_start' and payload.get('result') in ('failed', 'rolled_back', 'live',
                                                            'checked'):
        payload = _ship_release_reset(payload)
    dropped = [str(one) for one in prepared.get('dropped') or [] if one]
    dropped_note = f'; dropped from the list: {", ".join(dropped)}' if dropped else ''
    state_row = None
    if not existing or existing.get('stamp') != stamp or \
            payload.get('result') in ('failed', 'rolled_back'):
        _ship_release_mark(data_dir, payload, 'planned', '', write=True)
        state_row = deploy_integrate_shared_row(
            res, 'release_list', started, 'ok',
            f'{stamp} -> {release_path}{dropped_note}', reason='')
        res['release'].update(result='planned', path=str(release_path))
    for error, reason in ((_ship_check_ranges(roots, merged), 'range_excluded'),
                          (str(prepared.get('locked_error') or ''), 'locked_conflict')):
        if error:
            _ship_release_mark(data_dir, payload, 'failed', error)
            if state_row is not None:
                state_row.update(result='failed', detail=error, reason=reason, error=error)
            else:
                deploy_integrate_shared_row(
                    res, 'release_list', started, 'failed', error, reason=reason, error=error)
            res['error'] = error
            res['release'].update(result='failed')
            return False
    if state_row is None:
        deploy_integrate_shared_row(
            res, 'release_list', started, 'ok',
            f'{stamp} -> {release_path}{dropped_note}', reason='')
    build = _ship_build_step(res, log, main, data_dir, payload, stamp, profile)
    if build is None:
        return False
    env_python = str(build.get('python') or '')
    checked = _ship_check_step(res, log, main, profile, data_dir, payload, env_python,
                               claude_home=claude_home)
    if not checked:
        return False
    if not _ship_switch_step(
            res, log, main, head, data_dir, payload, stamp, profile, claude_home,
            previous_stamp, lock_handle=lock_handle):
        return False
    return True


def _ship_build_step(res, log, main, data_dir, payload, stamp, profile):
    started = time.monotonic()
    if main:
        log.write(f'# build release {stamp}')
    timeout = _ship_timeout(profile, 'build')
    try:
        build = claude_plugin_venv_release_build(str(data_dir), payload, timeout=timeout)
    except Exception as bad:                         # noqa: BLE001 — builder failure is a row
        build = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(build, dict):
        build = {'ok': False, 'error': f'builder returned {type(build).__name__}'}
    if build.get('ok') is not True:
        message = build.get('error') or 'release environment build failed'
        if time.monotonic() - started > timeout:
            message = f'build timed out after {timeout:g} s: {message}'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(
            res, 'build', started, 'failed', message, reason='build_failed',
            error=message, tail=str(build.get('log') or message))
        res['error'] = message
        res['release'].update(result='failed')
        return None
    build_sec = time.monotonic() - started
    if build_sec > timeout:
        message = f'build timed out after {timeout:g} s (builder returned after {build_sec:.1f} s)'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(
            res, 'build', started, 'failed', message, reason='build_timeout', error=message)
        res['error'] = message
        res['release'].update(result='failed')
        return None
    _ship_release_mark(data_dir, payload, 'built', '')
    deploy_integrate_shared_row(
        res, 'build', started, 'ok',
        str(build.get('detail') or build.get('path') or build.get('target') or f'built {stamp}'),
        reason='')
    return build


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


def _ship_check_step(res, log, main, profile, data_dir, payload, env_python,
                     claude_home=None):
    started = time.monotonic()
    error, records = _ship_check_environment(env_python, payload, profile, main, log)
    if not error:
        error = _ship_installed_launcher_check(env_python, claude_home, profile, log)
    if not error:
        error = _ship_dropin_check(records)
    package_result = {'error': '', 'checks': [], 'data': [], 'no_baseline': [], 'sec': 0.0}
    if not error:
        old_python = _ship_current_python(data_dir)
        if not Path(old_python).is_file():
            old_python = ''
        package_result = deploy_package_checks_step(
            env_python, old_python, main, _ship_timeout(profile, 'check'), log)
        error = package_result.get('error') or ''
    if error:
        _ship_release_mark(data_dir, payload, 'failed', error)
        deploy_integrate_shared_row(res, 'check', started, 'failed', error,
                                    reason='check_failed', error=error)
        res['error'] = error
        res['release'].update(result='failed')
        return False
    # A snapshot is taken in every run that has not switched yet: a run killed after the
    # check and a unit edited by hand in between must not roll back to the older day.
    previous_stamp = _ship_current_stamp(data_dir)
    previous_records = []
    if previous_stamp:
        previous = _ship_read_release(
            Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json')
        prev_services = previous.get('services') if isinstance(previous, dict) else None
        if isinstance(prev_services, dict):
            previous_records = [one for one in prev_services.get('records') or []
                                if isinstance(one, dict)]
    units = []
    for record in records:
        units.extend([f'{record.name}.service', f'{record.name}.timer'])
    for one in previous_records:
        name = str(one.get('name') or '')
        if name:
            units.extend([f'{name}.service', f'{name}.timer'])
    for record in records:
        units.extend(record.replaces)
    snapshot, snapshot_error = _ship_service_snapshot(
        units, main, log, _ship_timeout(profile, 'service'),
        masked_units={f'{record.name}.service' for record in records}
        | {f'{record.name}.timer' for record in records if record.schedule})
    if snapshot_error:
        _ship_release_mark(data_dir, payload, 'failed', snapshot_error)
        deploy_integrate_shared_row(
            res, 'check', started, 'failed', snapshot_error,
            reason='check_failed', error=snapshot_error)
        res['error'] = snapshot_error
        res['release'].update(result='failed')
        return False
    payload['services'] = {
        'records': [_ship_record_payload(record) for record in records],
        'previous_records': previous_records,
        'snapshot': snapshot,
    }
    _ship_release_mark(data_dir, payload, 'checked', '')
    deploy_integrate_shared_row(res, 'check', started, 'ok',
                                _ship_check_detail(env_python, records, package_result), reason='')
    return True


def _ship_switch_step(res, log, main, head, data_dir, payload, stamp, profile, claude_home,
                      previous_stamp, lock_handle=None):
    started = time.monotonic()
    if previous_stamp and (Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json').is_file() \
            and not (Path(data_dir) / DEPLOY_SHIP_VENVS_DIR / previous_stamp).is_dir():
        message = (f'previous generation {previous_stamp} is missing, so a rollback would '
                   f'have nothing to return to; the machine is still on {previous_stamp}; '
                   f'next: restore the generation, then run the release again')
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(res, 'switch', started, 'failed', message,
                                    reason='previous_missing', error=message)
        res['error'] = message
        res['release'].update(result='failed')
        return False
    lock_error = _ship_release_lock_still(
        lock_handle, Path(data_dir) / DEPLOY_SHIP_RELEASE_LOCK)
    if lock_error:
        _ship_release_mark(data_dir, payload, 'failed', lock_error)
        deploy_integrate_shared_row(res, 'switch', started, 'failed', lock_error,
                                    reason='lock_replaced', error=lock_error)
        res['error'] = lock_error
        res['release'].update(result='failed')
        return False
    # `previous` is written before the link moves, and is never the own stamp: a switch
    # that returns late still moved `current`, and the next run must know where back is.
    try:
        previous_before = _ship_current_stamp(data_dir)
    except RuntimeError:
        previous_before = ''
    if previous_before == stamp:
        previous_before = str(payload.get('previous') or '') if \
            payload.get('previous') != stamp else ''
    if previous_before:
        payload['previous'] = previous_before
        _ship_write_release(data_dir, payload)
    try:
        switch = claude_plugin_venv_release_switch(str(data_dir), stamp)
    except Exception as bad:                         # noqa: BLE001 — switch failure is a row
        switch = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(switch, dict):
        switch = {'ok': bool(switch)}
    if switch.get('ok') is not True:
        message = switch.get('error') or 'current switch failed'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(res, 'switch', started, 'failed', message,
                                    reason='switch_failed', error=message)
        res['error'] = message
        res['release'].update(result='failed')
        return False
    switch_previous = switch.get('previous') or previous_before or previous_stamp
    if switch_previous == stamp:
        switch_previous = previous_before
    payload['previous'] = switch_previous
    _ship_write_release(data_dir, payload)
    if time.monotonic() - started > _ship_timeout(profile, 'switch'):
        # The link already moved, so the slowness is an after-switch failure: go through
        # the rollback instead of leaving `current` on a release marked failed.
        message = f'switch timed out after {_ship_timeout(profile, "switch"):g} s'
        deploy_integrate_shared_row(res, 'switch', started, 'failed', message,
                                    reason='switch_timeout', error=message)
        _ship_release_event(main, 'switch', payload,
                            _ship_read_release(Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR
                                               / f'{switch_previous}.json') if switch_previous
                            else None, 'failed')
        _ship_release_rollback(
            res, log, main, data_dir, payload, claude_home,
            switch_previous, message, profile)
        return False
    deploy_integrate_shared_row(
        res, 'switch', started, 'ok',
        f'current -> {stamp} (previous {switch_previous or "none"})', reason='')
    res['release'].update(result='checked', previous=switch_previous)
    previous_payload = _ship_read_release(
        Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{switch_previous}.json') \
        if switch_previous else None
    outcome = _ship_after_switch(res, log, main, head, profile, data_dir, claude_home,
                                 dry_run=False, payload=payload)
    if outcome == 'ok':
        _ship_release_mark(data_dir, payload, 'live', '')
        res['release'].update(result='live')
        _ship_release_event(main, 'switch', payload, previous_payload, 'live', res['steps'])
        _ship_cleanup_generations(data_dir, payload, log, res)
        return True
    if outcome == 'publish_failed':
        res['release'].update(result='checked', previous=switch_previous)
        _ship_release_event(main, 'switch', payload, previous_payload, 'checked')
        return False
    _ship_release_rollback(
        res, log, main, data_dir, payload, claude_home,
        switch_previous, 'post-switch step failed', profile)
    return False
