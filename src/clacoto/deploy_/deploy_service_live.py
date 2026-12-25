"""The live service checks of a release: health answers, sockets, process trees and launchers.

Search: check live services, service health answer, socket owner process tree, installed launcher check.
Documentation: deploy_ship
"""
import json
import os
import time
from pathlib import Path
from clacoto.deploy_ import deploy_service
from clacoto.deploy_ import deploy_service_snapshot
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_plugin import deploy_plugin_registry_file
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.deploy_.deploy_integrate import deploy_integrate_shared_run

_SHIP_LAUNCHER_PROBE = (
    "import json, sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from claude_plugin import claude_plugin_launcher\n"
    "print(json.dumps({'ok': bool(claude_plugin_launcher.claude_plugin_launcher_python_ready(sys.argv[2]))}))\n"
)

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
    service_limit = deploy_ship_release._ship_timeout(profile, 'service')
    packages = payload.get('packages') or []
    previous_packages = []
    previous_stamp = str(payload.get('previous') or '')
    if previous_stamp:
        previous = deploy_ship_release._ship_read_release(
            Path(data_dir) / deploy_ship_release.DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json')
        if previous:
            previous_packages = previous.get('packages') or []
    env_python = deploy_ship_release._ship_current_python(data_dir)
    runtime_bin = str(Path(env_python).parent)
    still = []
    for record in records:
        expected = deploy_service._ship_service_version(record, packages)
        if record.schedule:
            fields, error = deploy_service_snapshot._ship_unit_show(
                f'{record.name}.timer', main or Path.cwd(), log, service_limit)
            if error:
                return error, still
            enabled = str(fields.get('UnitFileState') or '')
            active = str(fields.get('ActiveState') or '')
            if enabled not in ('enabled', 'enabled-runtime') or active != 'active':
                return (f'service {record.name}: timer is not enabled and active '
                        f'(enabled={enabled or "no"}, active={active or "no"})'), still
            service_fields, error = deploy_service_snapshot._ship_unit_show(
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
                old_expected = deploy_service._ship_service_version(record, previous_packages)
            deadline = time.monotonic() + service_limit
            error, old = deploy_service._ship_service_wait(
                record, expected, deadline, old_expected=old_expected)
            if error:
                return error, still
            if old:
                still.append(f'{record.name}.service')
            fields, unit_error = deploy_service_snapshot._ship_unit_show(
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
        first, error = deploy_service_snapshot._ship_unit_show(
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
        second, error = deploy_service_snapshot._ship_unit_show(
            f'{record.name}.service', main or Path.cwd(), log, service_limit)
        if error:
            return error, still
        second_pid = str(second.get('MainPID') or '')
        if str(second.get('ActiveState') or '') != 'active' or second_pid != first_pid:
            return (f'service {record.name}: main PID changed between reads '
                    f'({first_pid} -> {second_pid or "none"})'), still
    return '', still

def _ship_environment_probe(env_python, main, profile, post_switch=False):
    timeout = deploy_ship_release._ship_timeout(profile, 'check')
    probe = {'ok': None, 'detail': 'no environment interpreter to probe'}
    started = time.monotonic()
    if env_python:
        try:
            result = deploy_ship_release.claude_plugin_venv_probe(env_python, timeout=timeout, isolated=True)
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
    records, error = deploy_service._ship_service_discover(
        env_python, deploy_ship_release._ship_timeout(profile, 'service'), log)
    if error:
        return error, []
    return deploy_service._ship_service_precheck(records, payload, env_python, main, profile, log), records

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
            cwd=root, env=deploy_profile_env(), timeout=deploy_ship_release._ship_timeout(profile, 'check'),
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
