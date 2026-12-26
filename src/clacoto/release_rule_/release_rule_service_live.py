"""Live service readings: rendered units, processes and command files.

Search: release lint live services, running service, process generation, declared units.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_meta import deploy_meta_normalize_name
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_CURRENT_LINK, DEPLOY_SHIP_VENVS_DIR, _ship_current_release
from clacoto_tools.proc_.proc_ps import proc_ps_list
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord, systemd_service_record_discover
from clacoto_tools.systemd_.systemd_status import systemd_status_get
from pathlib import Path
import os
import re
from clacoto.release_rule_.release_rule_env import _lint_env_references
from clacoto.release_rule_.release_rule_generation import DEPLOY_LINT_RUNTIME_ENV, _lint_current_generation_stamp, _lint_unit_dir
from clacoto_tools.config_.config_root import config_root_layer_checkout
from clacoto.release_rule_.release_rule_base import _lint_finding

try:
    from claude_plugin.claude_plugin_release_lock import claude_plugin_release_lock_held
    from claude_plugin.claude_plugin_venv import _venv_process_generation
except ImportError:                                  # a checkout without the scripts floor on sys.path
    import sys
    _checkout = config_root_layer_checkout(__file__)
    _scripts = _checkout / 'scripts' if _checkout else None
    if _scripts is not None and _scripts.is_dir() and str(_scripts) not in sys.path:
        sys.path.insert(0, str(_scripts))
    from claude_plugin.claude_plugin_release_lock import claude_plugin_release_lock_held
    from claude_plugin.claude_plugin_venv import _venv_process_generation

def _lint_declared_unit(unit, name, data, row):
    found = []
    if not unit.is_file():
        return [_lint_finding(str(unit), f'declared service {name!r} has no unit file',
                              'install the unit rendered from its service record')]
    try:
        text = unit.read_text(encoding='utf-8', errors='replace')
    except OSError as bad:
        return [_lint_finding(str(unit), f'cannot read declared unit: {bad}',
                              'make the unit readable')]
    exec_lines = [line for line in text.splitlines()
                  if line.strip().startswith('ExecStart=')]
    if not exec_lines:
        found.append(_lint_finding(str(unit), f'unit {unit.name} has no ExecStart',
                                   'install the unit rendered from its service record'))
    for line in exec_lines:
        if not _lint_text_uses_current(line, data):
            found.append(_lint_finding(
                str(unit), f'unit {unit.name} ExecStart does not use venvs/current: {line.strip()}',
                'install the unit from the current runtime environment'))
    return found

def _lint_declared_timer(timer, name):
    if not timer.is_file():
        return [_lint_finding(str(timer), f'declared scheduled service {name!r} has no timer file',
                              'install the timer rendered from its service record')]
    try:
        text = timer.read_text(encoding='utf-8', errors='replace')
    except OSError as bad:
        return [_lint_finding(str(timer), f'cannot read timer: {bad}', 'make the timer readable')]
    unit = re.search(r'(?m)^Unit=(.+)$', text)
    if unit and unit.group(1).strip() != f'{name}.service':
        return [_lint_finding(str(timer),
                              f'timer {timer.name} starts {unit.group(1).strip()}, '
                              f'not {name}.service',
                              'render the timer from the service record')]
    return []

def _lint_running_service(name, data):
    unit = f'{name}.service'
    try:
        got = systemd_status_get(unit, user=True)
    except Exception as bad:                         # noqa: BLE001 — probe failure is a stop
        return [_lint_finding(str(data), f'cannot read running state of {unit}: {bad}',
                              'make systemd status readable for the service')]
    pid = int(got.get('pid') or 0)
    if str(got.get('state') or '') != 'active' or pid <= 0:
        return [_lint_finding(
            str(data), f'declared service {unit} is not running (state '
            f'{got.get("state", "unknown")!r}, pid {pid})',
            'start the service from the current runtime environment')]
    rows, proc_error = proc_ps_list(limit=0)
    cmdline = ''
    for row in rows or []:
        if row.get('pid') == pid:
            cmdline = str(row.get('cmdline') or '')
            break
    if not cmdline:
        why = f': {proc_error}' if proc_error else ''
        return [_lint_finding(
            f'/proc/{pid}/cmdline', f'cannot read the command line of {unit} (pid {pid}){why}',
            'let the service run so its interpreter can be checked')]
    generation = _lint_process_generation(pid, data, cmdline)
    if generation is not None:
        current_stamp = _lint_current_generation_stamp(data)
        if generation == current_stamp:
            return []
        return [_lint_finding(
            f'/proc/{pid}/cmdline',
            f'{unit} process runs generation {generation or "an older one"}, not the '
            f'current {current_stamp or "?"}: {cmdline[:120]}',
            'restart the service from the current runtime environment')]
    why = ': the process is gone' if not Path(f'/proc/{pid}').is_dir() else ''
    return [_lint_finding(
        f'/proc/{pid}/cmdline',
        f'cannot tell which generation {unit} (pid {pid}) runs{why}: {cmdline[:120]}',
        'let the service run in a readable /proc so its generation can be checked')]

def _lint_process_generation(pid, data, cmdline):
    """The generation a service process really runs, or None when it cannot be decided.

    The text `venvs/current` in a command line is not a generation: a process started
    that way before the switch still runs the old one. The same function the cleanup
    uses resolves it from `/proc/<pid>` (command line, environment, mapped files, and
    the start time against the link's change); a concrete generation named in the
    command line answers even when `/proc/<pid>` is not there; a bare `venvs/current`
    does not. `''` means the process started before the last switch and runs an older
    generation that cannot be named.
    """
    for name in re.findall(r'venvs/([A-Za-z0-9_.@+-]+)', str(cmdline or '')):
        if name != DEPLOY_SHIP_CURRENT_LINK:
            return name
    if not (Path(f'/proc/{pid}').is_dir()):
        return None
    kind, value = _venv_process_generation(
        pid, Path(data) / DEPLOY_SHIP_VENVS_DIR,
        Path(data) / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK)
    if kind == 'generation':
        return value
    if kind == 'current':
        return _lint_current_generation_stamp(data)
    if kind == 'unknown':
        return ''
    return None

def _lint_text_uses_current(text, data):
    value = str(text or '')
    current = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK
    candidates = {str(current)}
    for base in (data, Path(data).resolve()):
        candidates.add(str(base / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK))
    for candidate in candidates:
        pattern = (r'(?<![A-Za-z0-9_.@-])' + re.escape(candidate)
                   + r'(?![A-Za-z0-9_.@-])')
        if re.search(pattern, value):
            return True
    return False

def _lint_env_is_current_generation(value, data):
    stamp = _lint_current_generation_stamp(data)
    if not stamp:
        return False
    text = str(value or '').replace('\\', '/').rstrip('/')
    if text.startswith('venvs/'):
        prefix, rest = '', text[len('venvs/'):]
    elif '/venvs/' in text:
        prefix, rest = text.split('/venvs/', 1)
        prefix = prefix.rstrip('/')
    else:
        return False
    if rest.split('/', 1)[0] != stamp:
        return False
    if not prefix:
        return True
    bases = {str(data).rstrip('/'), str(Path(data).resolve()).rstrip('/')}
    return prefix in bases

def _lint_live_service_records(context):
    """The release's records and their owning package; malformed rows are left to repo rules."""
    data = context['data']
    payload = context.get('current_release') or _ship_current_release(data) or {}
    packages = payload.get('packages') if isinstance(payload.get('packages'), list) else []
    stored = payload.get('services') if isinstance(payload.get('services'), dict) else None
    if stored is not None and isinstance(stored.get('records'), list):
        raw = stored['records']
        records = []
        for one in raw:
            if not isinstance(one, dict):
                continue
            try:
                record = ServiceRecord(**one)
            except (TypeError, ValueError):
                continue
            records.append((record, _lint_service_package(record.name, packages)))
        return records
    got = systemd_service_record_discover()
    return [(one, _lint_service_package(one.name, packages))
            for one in got.get('records') or [] if hasattr(one, 'name')]

def _lint_service_package(name, packages):
    """The longest package name that prefixes the service name, normalized or empty."""
    best = ''
    for one in packages or []:
        package = one if isinstance(one, str) else (
            one.get('name') if isinstance(one, dict) else '')
        package = deploy_meta_normalize_name(package)
        if package and (name == package or name.startswith(package + '-')) \
                and len(package) > len(best):
            best = package
    return best

def _lint_service_file_state(path, expected):
    """Empty when the file equals the rendered text; otherwise the fact for one finding."""
    if not path.is_file():
        return 'is missing'
    try:
        text = path.read_text(encoding='utf-8')
    except OSError as bad:
        return f'cannot be read: {bad}'
    return '' if text == expected else 'differs from the rendered record'

def _lint_runtime_dir(data):
    """The runtime environment the live service rules inspect; an explicit env override wins."""
    override = os.environ.get(DEPLOY_LINT_RUNTIME_ENV, '').strip()
    if override:
        return Path(override)
    return Path(data) / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK

def _lint_declared_unit_names(raw):
    names = set()
    for one in raw:
        if not isinstance(one, dict):
            continue
        name = str(one.get('name') or '')
        if name:
            names.add(f'{name}.service')
            names.add(f'{name}.timer')
        for unit in one.get('replaces') or []:
            if unit:
                names.add(str(unit))
    return names

def _lint_text_points_data(text, data):
    value = str(text or '')
    candidates = {str(data), str(Path(data).resolve())}
    for candidate in candidates:
        pattern = (r'(?<![A-Za-z0-9_.@-])' + re.escape(candidate)
                   + r'(?![A-Za-z0-9_.@-])')
        if re.search(pattern, value):
            return True
    name = Path(data).name
    if name and re.search(r'(?<![A-Za-z0-9_.@-])plugins/data/' + re.escape(name)
                          + r'(?![A-Za-z0-9_.@-])', value):
        return True
    return 'CLAUDE_PLUGIN_DATA' in value

def _lint_machine_command_files(context, declared):
    data, home = context['data'], context['claude_home']
    files = []
    unit_dir = _lint_unit_dir()

    def add(path, kind):
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            text = ''
        if kind == 'unit':
            if path.name in declared or _lint_text_points_data(text, data):
                files.append((path, kind, text))
        elif _lint_text_points_data(text, data):
            files.append((path, kind, text))

    try:
        if unit_dir.is_dir():
            for path in sorted(unit_dir.iterdir()):
                if path.is_file() and path.suffix in ('.service', '.timer'):
                    add(path, 'unit')
    except OSError:
        pass
    for name in ('settings.json', 'settings.local.json'):
        path = home / name
        if path.is_file():
            add(path, 'settings file')
    commands = home / 'commands'
    try:
        if commands.is_dir():
            for path in sorted(commands.rglob('*')):
                if path.is_file():
                    add(path, 'command file')
    except OSError:
        pass
    return files

def _lint_file_outside_refs(path, kind, data, text=None):
    found = []
    try:
        lines = (text if text is not None
                 else path.read_text(encoding='utf-8', errors='replace')).splitlines()
    except OSError:
        return []
    for number, line in enumerate(lines, 1):
        if line.strip().startswith('#'):
            continue
        bad = _lint_env_references(line)
        if not bad and 'venvs/current' in line and not _lint_text_uses_current(line, data):
            bad = ['venvs/current outside ' + str(data)]
        for env in bad:
            found.append(_lint_finding(
                str(path), f'{kind} line {number} names another environment: {env}',
                'point every unit, settings file and command file at this data dir\'s '
                'venvs/current'))
    return found

def _lint_declared_units(context):
    """The unit names the current release's stored records (or discovery) declare."""
    data = context['data']
    payload = _ship_current_release(data) or {}
    stored = payload.get('services') if isinstance(payload.get('services'), dict) else None
    if stored is not None and isinstance(stored.get('records'), list):
        raw = stored['records']
    else:
        got = systemd_service_record_discover()
        raw = [{'name': one.name, 'command': one.command, 'schedule': one.schedule,
                'replaces': list(one.replaces)} for one in got.get('records') or []
               if hasattr(one, 'name')]
    return _lint_declared_unit_names(raw)
