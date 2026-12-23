"""The service pattern: one frozen service record per service, rendered to a unit and timer.

Search: check service record, service_/service.py layout, service name plugin prefix,
service port unique, service console script, service environment path, service health path,
service installed unit live, service active timer live, service runtime environment live.
Documentation: pattern_lint

The kind is a package's service record file `service_/service.py` (and any Python file that
declares a `ServiceRecord`, or a hand-written `.service`/`.timer` template the record replaces).
The rules read the record with `ast`, never import it, and the live rules compare the installed
unit, timer, process and health address with the record.
"""
from __future__ import annotations

import ast
import dataclasses
import importlib.metadata
import json
import os
import re
import shlex
import time
from pathlib import Path

from clacoto.pattern_.pattern_lint import (
    _pattern_lint_files,
    _pattern_lint_finding,
    _pattern_lint_json,
    _pattern_lint_read_text,
    _pattern_lint_repo_root,
    _pattern_lint_toml,
    pattern_lint_findings,
)
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord

# The field names come from the record itself, so a field added to ServiceRecord
# (replaces, after_release) is read here without a second list to keep in step.
_SERVICE_FIELDS = tuple(field.name for field in dataclasses.fields(ServiceRecord))
_SERVICE_UNREADABLE = object()
_SERVICE_TEMPLATE_SUFFIXES = ('.service.tmpl', '.timer.tmpl', '.service', '.timer')
_SERVICE_RUNTIME_ENV = 'CLACOTO_SERVICE_RUNTIME'
_SERVICE_UNIT_DIR_ENV = 'CLACOTO_SERVICE_UNIT_DIR'


def pattern_service_match(path) -> bool:
    """True for a service record file, a hand-written unit template, or a file declaring one.
    Search: match service record, find service_/service.py, match service template.
    """
    spot = Path(path)
    if spot.parent.name == 'pattern_' and spot.name.startswith('pattern_'):
        return False
    if _pattern_service_is_test(spot):
        return False
    if spot.name in ('service.py', 'service') and spot.parent.name == 'service_':
        return True
    if _pattern_service_is_template(spot):
        return True
    if spot.suffix != '.py':
        return False
    text, error = _pattern_lint_read_text(spot)
    if error or not re.search(r'\bServiceRecord\s*\(', text):
        return False
    return _pattern_service_declares(text)


def pattern_service_place(path) -> list:
    """Records are declared only in the package's `service_/service.py`, each name once.
    Search: service record place, service_/service.py only, service name once.
    """
    spot = Path(path)
    if spot.suffix != '.py':
        return []
    root = _pattern_lint_repo_root(spot)
    rows = _pattern_service_records(spot)
    if not rows:
        return []
    allowed = _pattern_service_record_file(spot)
    all_rows = _pattern_service_all_records(root)
    rel = _pattern_service_rel(root, spot)

    def check(row):
        name = row['name'] if isinstance(row['name'], str) else '<unreadable>'
        if not allowed:
            return _pattern_service_finding(row, f"service '{name}' declared in service_/service.py", f"service '{name}' declared in {rel}:{row['line']}", 'move the record to the package service_/service.py')
        if not isinstance(row['name'], str):
            return []
        same = [one for one in all_rows if one[1]['name'] == name]
        if len(same) <= 1:
            return []
        first_file, first_row = min(same, key=lambda one: (str(one[0]), one[1]['line']))
        if first_file == spot and first_row['line'] == row['line']:
            return []
        return _pattern_service_finding(row, f"service '{name}' declared once in service_/service.py", f"service '{name}' declared {len(same)} times", 'keep one ServiceRecord per service name in the package')

    return pattern_lint_findings(((row['line'], row) for row in rows), check)


def pattern_service_name(path) -> list:
    """Every service name is the plugin name or starts with the plugin name plus a hyphen.
    Search: service name prefix, service named after plugin, service record name.
    """
    spot = Path(path)
    if spot.suffix != '.py':
        return []
    rows = _pattern_service_records(spot)
    if not rows:
        return []
    plugin = _pattern_service_plugin_name(spot)
    others = _pattern_service_installed_plugin_names()

    def check(row):
        name = row['name']
        if not isinstance(name, str):
            return _pattern_service_finding(row, 'a literal service name', 'missing or unreadable name')
        if not plugin:
            return _pattern_service_finding(row, f"service '{name}' named after the plugin", 'no plugin name in plugin.json or pyproject.toml')
        if not (name == plugin or name.startswith(plugin + '-')):
            return _pattern_service_finding(row, f"service '{name}' equals plugin name '{plugin}' or starts with '{plugin}-'", f"service '{name}'")
        for other in others:
            if other != plugin and other.startswith(plugin + '-') \
                    and (name == other or name.startswith(other + '-')):
                return _pattern_service_finding(row, f"service '{name}' not named after another installed plugin '{other}'", f"service '{name}' matches installed plugin '{other}'", 'rename the service or leave the other plugin to own that name')
        return []

    return pattern_lint_findings(((row['line'], row) for row in rows), check)


def pattern_service_port(path) -> list:
    """Ports are unique among installed services and the number is written once in the package.
    Search: service port unique, service port written once, installed services port collision.
    """
    spot = Path(path)
    if spot.suffix != '.py':
        return []
    root = _pattern_lint_repo_root(spot)
    rows = _pattern_service_records(spot)
    if not rows:
        return []
    all_rows = _pattern_service_all_records(root)
    installed = _pattern_service_installed_records()
    occurrences = {}

    def check(row):
        name = row['name']
        port = row['port']
        if isinstance(port, bool) or not isinstance(port, int):
            return _pattern_service_finding(row, f"service '{name}' port as an integer", f'port {port!r}')
        if port <= 0:
            return []
        others = []
        for other_name, other_port in installed:
            if other_name != name and other_port == port:
                others.append(other_name)
        for other_path, other in all_rows:
            other_name = other['name']
            if other_name != name and other.get('port') == port:
                others.append(other_name)
        out = []
        if others:
            unique = sorted({str(one) for one in others})
            out.append(_pattern_service_finding(row, f"service '{name}' port {port} unique among installed services", f"port {port} also used by service '{unique[0]}'" + (f' and {len(unique) - 1} more' if len(unique) > 1 else ''), 'give each service its own port or move the shared one to one owner'))
        if port not in occurrences:
            occurrences[port] = _pattern_service_port_occurrences(root, port)
        places = occurrences[port]
        if len(places) > 1:
            hint = '; '.join(f'{_pattern_service_rel(root, path)}:{line}'
                             for path, line in places if not (path == spot and line == row['line']))
            out.append(_pattern_service_finding(row, f"service '{name}' port {port} written once in package Python", f'port {port} written {len(places)} times', 'keep the number only in the service record; the unit reads it from port='))
        return out

    return pattern_lint_findings(((row['line'], row) for row in rows), check)


def pattern_service_command(path) -> list:
    """The first word of the record command is a console script in the package pyproject.
    Search: service console script, service command in pyproject scripts, service record command.
    """
    spot = Path(path)
    if spot.suffix != '.py':
        return []
    rows = _pattern_service_records(spot)
    if not rows:
        return []
    root = _pattern_lint_repo_root(spot)
    data, error = _pattern_lint_toml(root / 'pyproject.toml')
    project = data.get('project') if isinstance(data, dict) else None
    scripts = project.get('scripts') if isinstance(project, dict) else None
    scripts = scripts if isinstance(scripts, dict) else {}

    def check(row):
        name = row['name']
        command = row['command']
        if not isinstance(command, str):
            return _pattern_service_finding(row, f"service '{name}' command console script", 'missing or unreadable command')
        try:
            token = shlex.split(command)[0]
        except (ValueError, IndexError) as err:
            return _pattern_service_finding(row, f"service '{name}' command console script", f'error: {err}')
        if token not in scripts:
            return _pattern_service_finding(row, f"service '{name}' command console script '{token}' in pyproject.toml [project.scripts]", f"no console script '{token}'", 'declare the script under [project.scripts] in the package pyproject.toml')
        return []

    return pattern_lint_findings(((row['line'], row) for row in rows), check)


def pattern_service_environment(path) -> list:
    """No interpreter or environment path in the record and no hand-written unit template left.
    Search: service environment path, hand-written service template, service interpreter path.
    """
    spot = Path(path)
    if _pattern_service_is_template(spot):
        root = _pattern_lint_repo_root(spot)
        if any(_pattern_service_record_file(one)
               for one in _pattern_service_python_files(root)):
            return []
        return [_pattern_service_template_finding(spot, root)]
    if spot.suffix != '.py':
        return []
    rows = _pattern_service_records(spot)
    if not rows:
        return []
    root = _pattern_lint_repo_root(spot)
    templates = [_pattern_service_template_finding(one, root)
                 for one in _pattern_service_template_files(root)]

    def check(row):
        name = row['name'] if isinstance(row['name'], str) else '<unreadable>'
        out = []
        for field in ('name', 'description', 'health', 'schedule'):
            value = row.get(field)
            if not isinstance(value, str):
                continue
            bad = _pattern_service_env_path(value)
            if bad:
                out.append(_pattern_service_finding(row, f"service '{name}' field '{field}' without an interpreter or environment path", f"path '{bad}'", 'name the console script, not the interpreter or the environment'))
        if isinstance(row.get('command'), str):
            bad = _pattern_service_command_error(row['command'])
            if bad:
                out.append(_pattern_service_finding(row, f"service '{name}' field 'command' a console script", bad, 'use the console script name the package installs'))
        env = row.get('env')
        if isinstance(env, dict):
            for key, value in env.items():
                if not isinstance(value, str):
                    continue
                bad = _pattern_service_env_path(value)
                if bad:
                    out.append(_pattern_service_finding(row, f"service '{name}' field 'env' value for {key!r} without an environment path", f"path '{bad}'", 'leave interpreter and environment paths out of the record'))
        return out

    found = pattern_lint_findings(((row['line'], row) for row in rows), check)
    return found + templates


def pattern_service_health(path) -> list:
    """A service with a port declares its health path; the live rule asks that address for 200.
    Search: service health path, service port health required, service health route live.
    """
    spot = Path(path)
    if spot.suffix != '.py':
        return []
    rows = _pattern_service_records(spot)
    if not rows:
        return []

    def check(row):
        name = row['name'] if isinstance(row['name'], str) else '<unreadable>'
        port = row.get('port')
        health = row.get('health')
        if isinstance(port, bool) or not isinstance(port, int):
            return _pattern_service_finding(row, f"service '{name}' port as an integer", f'port {port!r}')
        if port > 0 and health != '/health':
            return _pattern_service_finding(row, f"service '{name}' port {port} has health path '/health'", f"health '{health}'")
        if port == 0 and isinstance(health, str) and health.strip():
            return _pattern_service_finding(row, f"service '{name}' without a port has no health path", f"health '{health}'")
        return []

    return pattern_lint_findings(((row['line'], row) for row in rows), check)


def pattern_service_unit_installed(path) -> list:
    """The installed unit and timer equal the record's rendered text (live).
    Search: installed service unit equals rendered, installed timer equals rendered, service unit drift.
    """
    runtime = _pattern_service_runtime_dir()
    unit_dir = _pattern_service_unit_dir()

    def check(row, record, name):
        if runtime is None:
            return [_pattern_service_finding(row, f"service '{name}' runtime environment for rendering", 'no runtime environment')]
        try:
            from clacoto_tools.systemd_.systemd_service_record import (
                systemd_service_record_timer,
                systemd_service_record_unit,
            )
            expected = systemd_service_record_unit(record, runtime)
            timer = systemd_service_record_timer(record, runtime) if record.schedule else ''
        except Exception as err:                          # noqa: BLE001 — a broken record is a finding
            return [_pattern_service_finding(row, f"service '{name}' rendered unit", f'error: {type(err).__name__}: {err}')]
        out = []
        found = _pattern_service_file_state(unit_dir / f'{record.name}.service', expected)
        if found:
            out.append(_pattern_service_finding(row, f'installed unit {record.name}.service equals rendered unit', found, 'run the release tool to install the unit from the record'))
        if record.schedule:
            found = _pattern_service_file_state(unit_dir / f'{record.name}.timer', timer)
            if found:
                out.append(_pattern_service_finding(row, f'installed timer {record.name}.timer equals rendered timer', found, 'run the release tool to install the timer from the record'))
        return out

    return _pattern_service_live_findings(path, check)


def pattern_service_active(path) -> list:
    """The service unit is active; a scheduled service checks its timer (live).
    Search: service unit active, scheduled service timer active, service is running.
    """
    def check(row, record, name):
        unit = f'{record.name}.timer' if record.schedule else f'{record.name}.service'
        status = _pattern_service_status(unit)
        state = status.get('state') if isinstance(status, dict) else 'unknown'
        if state != 'active':
            return [_pattern_service_finding(row, f"service '{name}' unit {unit} active", f'state {state}', 'start the unit or inspect its journal')]
        return []

    return _pattern_service_live_findings(path, check)


def pattern_service_health_live(path) -> list:
    """The health address answers 200 with its service and the runtime version (live).

    Search: service health answers 200, service health live, service health timeout,
    service health version contract.
    """
    runtime = _pattern_service_runtime_dir()
    package = _pattern_service_package_name(path)

    def check(row, record, name):
        if not record.port:
            return []
        answer = _pattern_service_health_ask(record)
        url = answer.get('url') or record.health
        if not answer.get('ok'):
            status = answer.get('status')
            found = f'HTTP {status}' if status is not None else (answer.get('reason') or 'no answer')
            return [_pattern_service_finding(row, f"service '{name}' health {url} answers 200", found, answer.get('reason') or 'the health address did not answer 200')]
        payload = answer.get('json')
        if payload is None and isinstance(answer.get('body'), str):
            try:
                payload = json.loads(answer['body'])
            except ValueError:
                payload = None
        if not isinstance(payload, dict):
            return [_pattern_service_finding(row, f"service '{name}' health {url} answers 200 JSON {{service, version}}", f"body {answer.get('body', '')!r}", 'answer /health with 200 and {"service", "version"}')]
        out = []
        if payload.get('service') != name:
            out.append(_pattern_service_finding(row, f"service '{name}' health JSON service field '{name}'", f"service {payload.get('service')!r}"))
        if runtime is None:
            out.append(_pattern_service_finding(row, f"service '{name}' runtime environment for health version", 'no runtime environment'))
        else:
            installed = _pattern_service_runtime_version(runtime, package)
            if not installed:
                out.append(_pattern_service_finding(row, f"service '{name}' health version installed in {runtime}", f'installed version unknown for package {package!r}'))
            elif payload.get('version') != installed:
                out.append(_pattern_service_finding(row, f"service '{name}' health version {installed}", f"version {payload.get('version')!r}"))
        return out

    return _pattern_service_live_findings(path, check)


def pattern_service_runtime(path) -> list:
    """The running process comes from the runtime environment and started after its link changed (live).
    Search: service process runtime environment, service runs from current, process outside runtime.
    """
    runtime = _pattern_service_runtime_dir()

    def check(row, record, name):
        if record.schedule:
            return []
        status = _pattern_service_status(f'{record.name}.service')
        state = status.get('state') if isinstance(status, dict) else 'unknown'
        pid = status.get('pid') if isinstance(status, dict) else 0
        if state != 'active' or not pid:
            return [_pattern_service_finding(row, f"service '{name}' process runs from runtime environment", 'no running process')]
        if runtime is None:
            return [_pattern_service_finding(row, f"service '{name}' process runs from runtime environment", 'no runtime environment')]
        script = _pattern_service_process_path(pid)
        if not script:
            return [_pattern_service_finding(row, f"service '{name}' process runs from runtime environment", f'no script path for pid {pid}')]
        script_dir = _pattern_service_script_dir(script)
        if not script_dir or not _pattern_service_under(script_dir, runtime):
            return [_pattern_service_finding(row, f"service '{name}' process runs from {runtime}", script, 'install the unit from the runtime environment record')]
        changed = _pattern_service_runtime_changed(runtime)
        started = _pattern_service_process_start(pid)
        if changed is None or started is None or started <= changed:
            return [_pattern_service_finding(row, f"service '{name}' process started after {runtime} changed", f'start {started} vs change {changed}', 'restart the service after switching the current environment')]
        return []

    return _pattern_service_live_findings(path, check)


PATTERN = {
    'entity': 'service',
    'page': 'pattern_service',
    'match': pattern_service_match,
    'rules': {
        'service_place': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_service_place},
        'service_name': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_service_name},
        'service_port': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_service_port},
        'service_command': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_service_command},
        'service_environment': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_service_environment},
        'service_health': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_service_health},
        'service_unit_installed': {
            'level': 'stop', 'checked': 'live', 'run': pattern_service_unit_installed},
        'service_active': {
            'level': 'stop', 'checked': 'live', 'run': pattern_service_active},
        'service_health_live': {
            'level': 'stop', 'checked': 'live', 'run': pattern_service_health_live},
        'service_runtime': {
            'level': 'stop', 'checked': 'live', 'run': pattern_service_runtime},
    },
}


def _pattern_service_records(path) -> list:
    spot = Path(path)
    text, error = _pattern_lint_read_text(spot)
    if error:
        return []
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    rows = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _pattern_service_call_name(node.func):
            continue
        fields = {_SERVICE_FIELDS[i]: _pattern_service_literal(a)
                  for i, a in enumerate(node.args) if i < len(_SERVICE_FIELDS)}
        fields.update({kw.arg: _pattern_service_literal(kw.value)
                       for kw in node.keywords if kw.arg in _SERVICE_FIELDS})
        row = {'line': node.lineno}
        for field in _SERVICE_FIELDS:
            if field not in fields:
                row[field] = None                     # absent: the record's default answers
            else:
                row[field] = fields[field]            # a value, or _SERVICE_UNREADABLE
        extra = [kw.arg for kw in node.keywords if kw.arg not in _SERVICE_FIELDS]
        if len(node.args) > len(_SERVICE_FIELDS):
            extra.append(f'{len(node.args) - len(_SERVICE_FIELDS)} positional argument(s)')
        if extra:
            row['extra'] = ', '.join(extra)
        rows.append(row)
    return rows


def _pattern_service_declares(text: str) -> bool:
    """True when the text names a record's fields; `ServiceRecord(**read)` rebuilds a record already read."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return True                                       # unreadable: the rules must still see it
    return any(isinstance(node, ast.Call) and _pattern_service_call_name(node.func)
               and (node.args or not node.keywords or any(kw.arg for kw in node.keywords))
               for node in ast.walk(tree))


def _pattern_service_call_name(func) -> bool:
    if isinstance(func, ast.Name):
        return func.id == 'ServiceRecord'
    if isinstance(func, ast.Attribute):
        return func.attr == 'ServiceRecord'
    return False


def _pattern_service_literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return _SERVICE_UNREADABLE


def _pattern_service_all_records(root) -> list:
    return [(path, row) for path in _pattern_service_python_files(root)
            for row in _pattern_service_records(path)]


def _pattern_service_python_files(root) -> list:
    return [path for path in _pattern_lint_files(Path(root))
            if path.suffix == '.py' and not _pattern_service_is_test(path)]


def _pattern_service_template_files(root) -> list:
    return [one for one in _pattern_lint_files(Path(root)) if _pattern_service_is_template(one)]


def _pattern_service_template_finding(path, root) -> dict:
    name = _pattern_service_template_name(path)
    rel = _pattern_service_rel(root, path)
    row = _pattern_lint_finding(
        1,
        f"service '{name}' unit rendered from service_/service.py",
        f'hand-written template {rel}',
        'delete the template; the record renders the unit and timer')
    row['file'] = str(path)
    return row


def _pattern_service_is_test(path) -> bool:
    spot = Path(path)
    return (spot.name.endswith('_test.py') or spot.name.startswith('test_')
            or spot.name == 'conftest.py' or any(part in ('tests', 'test') for part in spot.parts))


def _pattern_service_is_template(path) -> bool:
    name = Path(path).name
    return any(name.endswith(suffix) for suffix in _SERVICE_TEMPLATE_SUFFIXES)


def _pattern_service_template_name(path) -> str:
    name = Path(path).name.removesuffix('.tmpl')
    for suffix in ('.service', '.timer'):
        if name.endswith(suffix): return name[:-len(suffix)]
    return name


def _pattern_service_record_file(path) -> bool:
    spot = Path(path)
    return spot.name == 'service.py' and spot.parent.name == 'service_'


def _pattern_service_plugin_name(path) -> str:
    root = _pattern_lint_repo_root(Path(path))
    manifest = root / '.claude-plugin' / 'plugin.json'
    if manifest.is_file():
        data, error = _pattern_lint_json(manifest)
        if not error and isinstance(data, dict) and isinstance(data.get('name'), str):
            return data['name']
    data, error = _pattern_lint_toml(root / 'pyproject.toml')
    project = data.get('project') if isinstance(data, dict) else None
    if isinstance(project, dict) and isinstance(project.get('name'), str):
        return project['name']
    return next((parent.parent.name for parent in Path(path).resolve().parents
                 if parent.name == 'service_'), '')


def _pattern_service_rel(root, path) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve())).replace('\\', '/')
    except ValueError:
        return str(path)


def _pattern_service_installed_records() -> list:
    try:
        from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_discover
        found = systemd_service_record_discover()
        return [(record.name, record.port) for record in found.get('records') or []]
    except Exception:                                     # noqa: BLE001 — discovery is best effort
        return []


def _pattern_service_installed_plugin_names() -> list:
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_plugin_registry_entries
        rows = clacoto_plugin_registry_entries(os.path.expanduser('~'))
        return sorted({name for name, _install in rows if isinstance(name, str) and name})
    except Exception:                                     # noqa: BLE001 — registry is best effort
        return []


def _pattern_service_port_occurrences(root, port: int) -> list:
    places = []
    for path in _pattern_service_python_files(root):
        text, error = _pattern_lint_read_text(path)
        if error:
            continue
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            value = node.value if isinstance(node, ast.Constant) else None
            if (isinstance(value, int) and not isinstance(value, bool) and value == port) \
                    or (isinstance(value, str) and re.search(rf'(?<!\d){port}(?!\d)', value)):
                places.append((path, node.lineno))
    return places


def _pattern_service_env_path(value: str) -> str:
    patterns = (
        r'(?i)(?:^|[\s="\'`])(?:[^"\'\s`]*/)?python[0-9.]*(?=$|[\s:"\'`])',
        r'(?i)[^\s"\']*(?:\.?venv|virtualenv|site-packages)[^\s"\']*',
        r'(?i)(?:^|[\s="\'`])[^"\'\s`]*/bin/',
    )
    return next((match.group(0).strip() for pattern in patterns
                 if (match := re.search(pattern, value))), '')


def _pattern_service_command_error(command: str) -> str:
    try:
        from clacoto_tools.systemd_.systemd_service_record import ServiceRecord
        ServiceRecord(name='service', description='service', command=command)
    except ValueError as err:
        message = str(err)
        return message.split("field 'command'", 1)[1].lstrip(' :') \
            if "field 'command'" in message else ''
    except Exception:                                     # noqa: BLE001 — broken tools face
        pass
    return ''


def _pattern_service_objects(path) -> list:
    out = []
    for row in _pattern_service_records(path):
        unreadable = [field for field in _SERVICE_FIELDS
                      if row[field] is _SERVICE_UNREADABLE]
        if unreadable:
            out.append((row, None, 'unreadable value for ' + ', '.join(unreadable)))
            continue
        if row.get('extra'):
            out.append((row, None, f'unknown field(s): {row["extra"]}'))
            continue
        fields = {field: row[field] for field in _SERVICE_FIELDS
                  if row[field] is not None}
        try:
            out.append((row, ServiceRecord(**fields), ''))
        except Exception as err:                          # noqa: BLE001 — a broken record is a finding
            out.append((row, None, str(err)))
    return out


def _pattern_service_live_findings(path, check) -> list:
    live = _pattern_service_live_objects(path)
    if not live:
        return []
    out = []
    for row, record, error in live:
        name = record.name if record is not None else '<unreadable>'
        if error:
            out.append(_pattern_service_finding(row, f"service '{name}' valid record", f'error: {error}'))
            continue
        out.extend(check(row, record, name))
    return out


def _pattern_service_live_objects(path) -> list:
    return _pattern_service_objects(path) if _pattern_service_record_file(path) else []


def _pattern_service_runtime_dir():
    explicit = os.environ.get(_SERVICE_RUNTIME_ENV, '').strip()
    if explicit:
        return Path(explicit)
    try:
        found = sorted(Path.home().glob('.claude/plugins/data/clacoto*/venvs/current'))
    except OSError:
        return None
    return found[0] if found else None


def _pattern_service_unit_dir() -> Path:
    explicit = os.environ.get(_SERVICE_UNIT_DIR_ENV, '').strip()
    if explicit:
        return Path(explicit)
    return Path.home() / '.config' / 'systemd' / 'user'


def _pattern_service_status(unit: str) -> dict:
    try:
        from clacoto_tools.systemd_.systemd_status import systemd_status_get
        return systemd_status_get(unit, user=True)
    except Exception as err:                              # noqa: BLE001 — a broken status is a finding
        return {'code': -1, 'state': 'unknown', 'pid': 0, 'error': str(err)}


def _pattern_service_process_path(pid: int) -> str:
    try: raw = Path(f'/proc/{int(pid)}/cmdline').read_bytes()
    except OSError: return ''
    parts = [one.decode('utf-8', errors='replace') for one in raw.split(b'\0') if one]
    if not parts: return ''
    first = parts[0]
    if Path(first).name.startswith('python') or Path(first).name in ('sh', 'bash', 'env'):
        return next((part for part in parts[1:] if not part.startswith('-')), '')
    return first


def _pattern_service_script_dir(script: str) -> str:
    try: return str(Path(script).parent.resolve())
    except OSError: return ''


def _pattern_service_runtime_changed(runtime):
    try: return os.lstat(str(runtime)).st_ctime
    except OSError: return None


def _pattern_service_process_start(pid: int):
    try:
        stat = Path(f'/proc/{int(pid)}/stat').read_text(encoding='utf-8')
        ticks = int(stat.rsplit(')', 1)[1].split()[19])
        uptime = float(Path('/proc/uptime').read_text(encoding='utf-8').split()[0])
        return time.time() - (uptime - ticks / os.sysconf('SC_CLK_TCK'))
    except (OSError, ValueError, IndexError):
        return None


def _pattern_service_package_name(path) -> str:
    path = Path(path)
    return path.parent.parent.name if path.parent.name == 'service_' else ''


def _pattern_service_runtime_version(runtime, package: str) -> str:
    if runtime is None or not package:
        return ''
    root = Path(runtime)
    try: sites = sorted({*root.glob('lib*/python*/site-packages'), *root.glob('lib/python*/dist-packages')})
    except OSError: return ''
    wanted = re.sub(r'[-_.]+', '-', package).lower()
    for site in sites:
        try:
            for dist in importlib.metadata.distributions(path=[str(site)]):
                name = (dist.metadata.get('Name') if dist.metadata else '') or ''
                if re.sub(r'[-_.]+', '-', name).lower() == wanted:
                    return dist.version or ''
        except Exception:                                 # noqa: BLE001 — unreadable site is skipped
            continue
    return ''


def _pattern_service_health_ask(record) -> dict:
    try:
        from clacoto_tools.systemd_.systemd_service_record import (
            systemd_service_record_health_ask,
        )
        return systemd_service_record_health_ask(record)
    except Exception as err:                              # noqa: BLE001 — a broken ask is a finding
        return {'ok': False, 'status': None, 'url': '', 'reason': str(err)}


def _pattern_service_under(process: str, runtime) -> bool:
    try:
        process_path = Path(os.path.realpath(process))
        runtime_path = Path(os.path.realpath(str(runtime)))
        return process_path == runtime_path or runtime_path in process_path.parents
    except OSError:
        return False


def _pattern_service_file_state(path: Path, expected: str) -> str:
    if not path.is_file():
        return 'missing'
    text, error = _pattern_lint_read_text(path)
    if error:
        return f'unreadable: {error}'
    return '' if text == expected else 'differs'


def _pattern_service_finding(row, expected, found, hint='') -> dict:
    return _pattern_lint_finding(row['line'], expected, found, hint)
