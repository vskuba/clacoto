"""Machine rules of deploy lint: generation, installed versions, services, lists and copies.

Search: release lint machine rules, generation installed versions services release lists plugin copies.
Documentation: deploy_lint

Each rule is a small function returning findings; every finding names the file, the fact and the
fix. The rule table lives in `deploy_lint`.
"""
import json
import os
import re
from pathlib import Path

from clacoto.deploy_.deploy_integrate import deploy_integrate_shared_normalize_name
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_CURRENT_LINK,
    DEPLOY_SHIP_RELEASE_DIR,
    DEPLOY_SHIP_VENVS_DIR,
    _ship_current_release,
    _ship_installed_rows,
    _ship_read_release,
)
from clacoto.deploy_.deploy_lint_repo import (
    DEPLOY_LINT_ENV_REF,
    _lint_env_references,
    _lint_env_value,
    _lint_finding,
    _lint_unique_findings,
    _lint_version_key,
    _lint_versions_equal,
)
from clacoto_tools.config_.config_root import config_root_layer_checkout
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
from clacoto_tools.proc_.proc_ps import proc_ps_list
from clacoto_tools.systemd_.systemd_service_record import (
    SERVICE_RECORD_UNIT_DIR,
    ServiceRecord,
    systemd_service_record_discover,
    systemd_service_record_health_ask,
    systemd_service_record_timer,
    systemd_service_record_unit,
)
from clacoto_tools.systemd_.systemd_status import systemd_status_get

# The runtime data directory's unit-directory seam and the release states that need a live holder.
DEPLOY_LINT_UNIT_DIR_ENV = 'CLACOTO_SERVICE_UNIT_DIR'
DEPLOY_LINT_RUNTIME_ENV = 'CLACOTO_SERVICE_RUNTIME'
DEPLOY_LINT_RELEASE_LOCK = 'ship.lock'
DEPLOY_LINT_INTERMEDIATE = ('planned', 'built', 'checked')
DEPLOY_LINT_BOOTSTRAP_PACKAGES = ('pip', 'setuptools')


# ── machine rules ──

def _lint_rule_current_generation_complete(context):
    data = context['data']
    current = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK
    if not current.is_symlink():
        return [_lint_finding(
            str(current), f'{current} is not a symlink to a generation',
            'point venvs/current at a complete release generation with a relative link')]
    raw = os.readlink(current)
    normalized = os.path.normpath(raw)
    parts = Path(normalized).parts
    if os.path.isabs(raw) or len(parts) != 1 or parts[0] in ('.', '..'):
        return [_lint_finding(
            str(current), f'{current} is a link to {raw!r}, not a relative generation name',
            'make venvs/current a relative link to a generation beside it')]
    stamp = parts[0]
    generation = data / DEPLOY_SHIP_VENVS_DIR / stamp
    if not generation.is_dir() or generation.is_symlink():
        return [_lint_finding(
            str(generation), f'generation {stamp} named by venvs/current is missing',
            'point venvs/current at a complete generation')]
    found = _lint_generation_findings(generation, stamp, str(current), require_list=True)
    release = generation / '.clacoto-release.json'
    payload = context.get('current_release')
    if release.is_file() and not payload:
        found.append(_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list is readable for the active generation',
            'release the repository once so venvs/current has a release list'))
    elif payload and str(payload.get('stamp') or '') != stamp:
        found.append(_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR / f'{stamp}.json'),
            f'current release list carries stamp {payload.get("stamp")!r}, not {stamp!r}',
            'release the repository once so the list matches the active generation'))
    return found


def _lint_rule_installed_versions_match_list(context):
    data = context['data']
    payload = _ship_current_release(data)
    if not payload:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list is readable for the active generation',
            'release the repository once so venvs/current has a release list')]
    python = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK / 'bin' / 'python'
    if not python.is_file():
        return [_lint_finding(
            str(python), 'the active generation has no bin/python',
            'switch to a complete generation built from the release list')]
    installed = _lint_installed_versions(python)
    expected = {}
    for one in payload.get('packages') or []:
        if isinstance(one, dict) and one.get('name'):
            expected[deploy_integrate_shared_normalize_name(one['name'])] = str(one.get('version') or '')
    for name, version in (payload.get('locked') or {}).items():
        if name:
            expected[deploy_integrate_shared_normalize_name(name)] = str(version or '')
    found = []
    for name, version in sorted(expected.items()):
        have = installed.get(name)
        if have is None:
            found.append(_lint_finding(
                str(python),
                f'{name} {version} from the list is not installed in the active generation',
                'rebuild the generation from the release list and switch to it'))
        elif not _lint_versions_equal(have, version):
            found.append(_lint_finding(
                str(python),
                f'{name} is installed at {have}, while the release list names {version}',
                'rebuild the generation from the release list and switch to it'))
    for name, version in sorted(installed.items()):
        if name in expected or name in DEPLOY_LINT_BOOTSTRAP_PACKAGES:
            continue
        found.append(_lint_finding(
            str(python),
            f'{name} {version} is installed in the active generation but the release '
            f'list does not name it (only {", ".join(DEPLOY_LINT_BOOTSTRAP_PACKAGES)} are '
            'bootstrap exceptions)',
            'rebuild the generation from the release list and switch to it'))
    return found


def _lint_rule_services_run_current(context):
    data = context['data']
    payload = _ship_current_release(data) or {}
    stored = payload.get('services') if isinstance(payload.get('services'), dict) else None
    if stored is not None and isinstance(stored.get('records'), list):
        raw = stored['records']
        error = ''
    else:
        got = systemd_service_record_discover()
        raw = [one for one in got.get('records') or [] if hasattr(one, 'name')]
        raw = [{'name': one.name, 'command': one.command, 'schedule': one.schedule,
                'replaces': list(one.replaces)} for one in raw]
        error = '; '.join(f"{one.get('package', '?')}: {one.get('reason', '?')}"
                          for one in got.get('errors') or [] if isinstance(one, dict))
    found = []
    ours = _lint_declared_unit_names(raw)
    if error:
        found.append(_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            f'declared services cannot all be read: {error}',
            'fix the broken service declaration entry point'))
    unit_dir = _lint_unit_dir()
    for one in raw:
        if not isinstance(one, dict) or not one.get('name'):
            found.append(_lint_finding(
                str(unit_dir), f'declared service row is malformed: {one!r}',
                'store one valid service record per row'))
            continue
        name = str(one['name'])
        unit = unit_dir / f'{name}.service'
        found.extend(_lint_declared_unit(unit, name, data, one))
        if one.get('schedule'):
            timer = unit_dir / f'{name}.timer'
            found.extend(_lint_declared_timer(timer, name))
        else:
            found.extend(_lint_running_service(name, data))
    for path, kind, text in _lint_machine_command_files(context, ours):
        found.extend(_lint_file_outside_refs(path, kind, data, text))
    return _lint_unique_findings(found)


def _lint_rule_service_unit_installed(context):
    """The installed unit and timer equal the text rendered from the release's record."""
    data = context['data']
    runtime = _lint_runtime_dir(data)
    unit_dir = _lint_unit_dir()
    found = []
    for record, _package in _lint_live_service_records(context):
        name = record.name
        try:
            expected = systemd_service_record_unit(record, runtime)
            timer = systemd_service_record_timer(record, runtime) if record.schedule else ''
        except Exception as bad:                         # noqa: BLE001 — a broken record is a stop
            found.append(_lint_finding(
                str(unit_dir / f'{name}.service'),
                f"service '{name}' unit cannot be rendered: {type(bad).__name__}: {bad}",
                'fix the record or install its console script in the current runtime'))
            continue
        unit = unit_dir / f'{name}.service'
        problem = _lint_service_file_state(unit, expected)
        if problem:
            found.append(_lint_finding(
                str(unit), f"installed unit {unit.name} for service '{name}' {problem}",
                'run the release tool to install the unit rendered from the record'))
        if record.schedule:
            path = unit_dir / f'{name}.timer'
            problem = _lint_service_file_state(path, timer)
            if problem:
                found.append(_lint_finding(
                    str(path), f"installed timer {path.name} for service '{name}' {problem}",
                    'run the release tool to install the timer rendered from the record'))
    return found


def _lint_rule_service_active(context):
    """The declared unit is active; a scheduled service is checked by its timer."""
    data = context['data']
    unit_dir = _lint_unit_dir()
    found = []
    for record, _package in _lint_live_service_records(context):
        unit = f'{record.name}.timer' if record.schedule else f'{record.name}.service'
        try:
            status = systemd_status_get(unit, user=True)
        except Exception as bad:                         # noqa: BLE001 — probe failure is a stop
            found.append(_lint_finding(
                str(unit_dir / unit), f"cannot read running state of {unit}: {bad}",
                'make systemd status readable for the service'))
            continue
        state = status.get('state') if isinstance(status, dict) else 'unknown'
        if state != 'active':
            found.append(_lint_finding(
                str(unit_dir / unit),
                f"service '{record.name}' unit {unit} is not active (state {state!r})",
                'start the unit or inspect its journal'))
    return found


def _lint_rule_service_health_live(context):
    """The health address answers 200 with the service name and the installed version."""
    data = context['data']
    runtime = _lint_runtime_dir(data)
    installed = _lint_installed_versions(runtime / 'bin' / 'python')
    found = []
    for record, package in _lint_live_service_records(context):
        if not record.port:
            continue
        answer = systemd_service_record_health_ask(record)
        url = answer.get('url') or record.health
        name = record.name
        if not answer.get('ok'):
            status = answer.get('status')
            reason = (f'HTTP {status}' if status is not None
                      else (answer.get('reason') or 'no answer'))
            found.append(_lint_finding(
                str(data), f"service '{name}' health {url} answers 200, found {reason}",
                answer.get('reason') or 'the health address did not answer 200'))
            continue
        payload = answer.get('json')
        if payload is None and isinstance(answer.get('body'), str):
            try:
                payload = json.loads(answer['body'])
            except ValueError:
                payload = None
        if not isinstance(payload, dict):
            found.append(_lint_finding(
                str(data), f"service '{name}' health {url} answers 200 JSON {{service, version}}, "
                f"found body {answer.get('body', '')!r}",
                'answer /health with 200 and {"service", "version"}'))
            continue
        if payload.get('service') != name:
            found.append(_lint_finding(
                str(data), f"service '{name}' health JSON service field '{name}', "
                f"found service {payload.get('service')!r}",
                'name this service in its health answer'))
        owner = package or _lint_service_package(name, list(installed))
        version = installed.get(deploy_integrate_shared_normalize_name(owner), '') if owner else ''
        if not owner or not version:
            found.append(_lint_finding(
                str(data), f"service '{name}' health version is unknown for package {owner!r} "
                f'in {runtime}',
                'install the package whose version the health answer reports'))
        elif payload.get('version') != version:
            found.append(_lint_finding(
                str(data), f"service '{name}' health version {version}, "
                f"found version {payload.get('version')!r}",
                'restart the service from the current runtime environment'))
    return found


def _lint_rule_service_runtime(context):
    """A running process comes from the current runtime generation."""
    data = context['data']
    found = []
    for record, _package in _lint_live_service_records(context):
        if record.schedule:
            continue
        name = record.name
        unit = f'{name}.service'
        try:
            status = systemd_status_get(unit, user=True)
        except Exception as bad:                         # noqa: BLE001 — probe failure is a stop
            found.append(_lint_finding(
                str(data), f"cannot read running state of {unit}: {bad}",
                'make systemd status readable for the service'))
            continue
        state = status.get('state') if isinstance(status, dict) else 'unknown'
        pid = int(status.get('pid') or 0) if isinstance(status, dict) else 0
        if state != 'active' or pid <= 0:
            found.append(_lint_finding(
                str(data), f"service '{name}' process runs from the runtime environment, "
                f"found no running process (state {state!r}, pid {pid})",
                'start the service from the current runtime environment'))
            continue
        rows, error = proc_ps_list(limit=0)
        cmdline = next((str(row.get('cmdline') or '') for row in rows or []
                        if row.get('pid') == pid), '')
        if not cmdline:
            why = f': {error}' if error else ''
            found.append(_lint_finding(
                f'/proc/{pid}/cmdline',
                f'cannot read the command line of {unit} (pid {pid}){why}',
                'let the service run so its interpreter can be checked'))
            continue
        generation = _lint_process_generation(pid, data, cmdline)
        current = _lint_current_generation_stamp(data)
        if generation is not None and generation == current:
            continue
        if generation is None:
            found.append(_lint_finding(
                f'/proc/{pid}/cmdline',
                f'service {unit} process generation cannot be told from the current '
                f'{current or "?"}: {cmdline[:120]}',
                'restart the service from the current runtime environment'))
            continue
        found.append(_lint_finding(
            f'/proc/{pid}/cmdline',
            f"service '{name}' process runs generation {generation or 'an older one'}, "
            f'not the current {current or "?"}: {cmdline[:120]}',
            'restart the service from the current runtime environment'))
    return found


def _lint_rule_previous_generation_complete(context):
    data = context['data']
    payload = _ship_current_release(data)
    if not payload:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list records a previous generation',
            'release the repository once so a rollback generation is recorded')]
    previous = str(payload.get('previous') or '')
    source = data / DEPLOY_SHIP_RELEASE_DIR / f'{payload.get("stamp", "")}.json'
    if not previous:
        return [_lint_finding(
            str(source), 'the current release list names no previous generation',
            'switch a release so the replaced generation is recorded as previous')]
    generation = data / DEPLOY_SHIP_VENVS_DIR / previous
    if not generation.is_dir() or generation.is_symlink():
        return [_lint_finding(
            str(generation), f'previous generation {previous} is missing',
            'keep the previous generation beside current so rollback is possible')]
    return _lint_generation_findings(generation, previous, str(generation), require_list=False)


def _lint_rule_release_lists_not_orphaned(context):
    data = context['data']
    directory = data / DEPLOY_SHIP_RELEASE_DIR
    found = []
    try:
        files = sorted(directory.glob('*.json'))
    except OSError as bad:
        return [_lint_finding(str(directory), f'cannot read release lists: {bad}',
                              'make the release directory readable')]
    held = _lint_release_lock_held(data)
    for path in files:
        payload = _ship_read_release(path)
        if not isinstance(payload, dict):
            found.append(_lint_finding(
                str(path), 'release list is unreadable JSON',
                'repair or remove the unreadable release list'))
            continue
        result = str(payload.get('result') or '')
        if result in DEPLOY_LINT_INTERMEDIATE and not held and not context.get('release_live'):
            found.append(_lint_finding(
                str(path),
                f"release list {payload.get('stamp', path.stem)!r} is left in {result!r} "
                'without a living release process',
                'resume the release with deploy_ship --resume, or mark the list failed'))
    return found


def _lint_rule_plugin_copies_match_list(context):
    data = context['data']
    payload = _ship_current_release(data)
    if not payload:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list is readable to compare installed plugin copies',
            'release the repository once so the list and plugin copies can be compared')]
    listed_rows = [one for one in payload.get('packages') or []
                   if isinstance(one, dict) and one.get('name')]
    names = [str(one.get('name')) for one in listed_rows]
    try:
        installed = _ship_installed_rows(context['claude_home'], known_names=names)
    except Exception as bad:                         # noqa: BLE001 — a broken registry is a stop
        return [_lint_finding(
            str(context['claude_home']), f'installed plugin registry cannot be read: {bad}',
            'repair the plugin registry before releasing')]
    by_name = {}
    for one in installed:
        if one.get('name') and one.get('plugin_copy') is not False:
            by_name[deploy_integrate_shared_normalize_name(one['name'])] = one
    listed_by_name = {deploy_integrate_shared_normalize_name(one['name']): one
                      for one in listed_rows}
    expected, unbounded = {}, []
    for one in listed_rows:
        fact = one.get('plugin_copy')
        name = deploy_integrate_shared_normalize_name(one['name'])
        if fact is True and not one.get('subdirectory'):
            expected[name] = one
        elif fact is None and not one.get('subdirectory'):
            unbounded.append(one)
        elif fact is False or one.get('subdirectory'):
            continue
    found = []
    for name, row in sorted(by_name.items()):
        listed = listed_by_name.get(name)
        fact = listed.get('plugin_copy') if isinstance(listed, dict) else None
        if listed is None or fact is False or listed.get('subdirectory'):
            found.append(_lint_finding(
                str(context['claude_home']),
                f'installed plugin copy {row.get("name")!r} is not a plugin copy in the '
                'release list',
                'update the plugin copies to the released set or mark the package '
                'plugin_copy true in the release list'))
            continue
        if not _lint_versions_equal(row.get('version'), listed.get('version')):
            found.append(_lint_finding(
                str(context['claude_home']),
                f'installed plugin copy {row.get("name")!r} is at version '
                f"{row.get('version')!r}, while the list names {listed.get('version')!r}",
                'update the plugin copies to the release list'))
        if str(row.get('commit') or '') != str(listed.get('commit') or ''):
            found.append(_lint_finding(
                str(context['claude_home']),
                f'installed plugin copy {row.get("name")!r} is at commit '
                f"{str(row.get('commit') or '')[:12]!r}, while the list names "
                f"{str(listed.get('commit') or '')[:12]!r}",
                'update the plugin copies to the release list'))
    for name, listed in sorted(expected.items()):
        if name not in by_name:
            found.append(_lint_finding(
                str(context['claude_home']),
                f'release list package {listed.get("name")!r} has no installed plugin copy',
                'update the plugin copies to the release list'))
    source = data / DEPLOY_SHIP_RELEASE_DIR / f'{payload.get("stamp", "")}.json'
    for listed in unbounded:
        name = deploy_integrate_shared_normalize_name(listed['name'])
        if name not in by_name:
            found.append(_lint_finding(
                str(source),
                f'release list package {listed.get("name")!r} has no plugin_copy fact and '
                'no installed plugin copy',
                'write plugin_copy true on a plugin copy row and plugin_copy false on a '
                'library row in the release list'))
    return found



# ── machine helpers ──

def _lint_claude_home(claude_home):
    if claude_home:
        return Path(claude_home).expanduser()
    return Path(os.environ.get('CLAUDE_CONFIG_DIR') or (Path.home() / '.claude')).expanduser()


def _lint_unit_dir():
    explicit = os.environ.get(DEPLOY_LINT_UNIT_DIR_ENV, '').strip()
    if explicit:
        return Path(explicit).expanduser()
    return Path(os.path.expanduser(SERVICE_RECORD_UNIT_DIR))


def _lint_generation_findings(generation, stamp, link, require_list):
    found = []
    python = generation / 'bin' / 'python'
    if not python.is_file():
        found.append(_lint_finding(str(python), f'generation {stamp} has no bin/python',
                                   'rebuild the generation from its release list'))
    marker = generation / '.clacoto-plugin-stamp'
    try:
        marked = marker.read_text(encoding='utf-8').strip()
    except OSError:
        marked = ''
    if marked != stamp:
        found.append(_lint_finding(
            str(marker),
            f'generation {stamp} carries active stamp {marked!r}, not {stamp!r}',
            'finish the build or point the link at the stamped generation'))
    release = generation / '.clacoto-release.json'
    if not release.is_file():
        if require_list:
            found.append(_lint_finding(
                str(release), f'generation {stamp} has no release list',
                'build and switch a complete release generation'))
        return found
    try:
        payload = json.loads(release.read_text(encoding='utf-8'))
    except (OSError, ValueError) as bad:
        found.append(_lint_finding(str(release), f'generation release list is unreadable: {bad}',
                                   'rebuild the generation from a readable release list'))
        return found
    if not isinstance(payload, dict) or str(payload.get('stamp') or '') != stamp:
        found.append(_lint_finding(
            str(release),
            f'generation {stamp} carries a release list for '
            f'{payload.get("stamp") if isinstance(payload, dict) else "?"!r}',
            'point the link at the generation whose release list stamp matches'))
        return found
    if not payload.get('packages') or not isinstance(payload.get('locked'), dict):
        found.append(_lint_finding(
            str(release), f'generation {stamp} release list is incomplete',
            'build the generation from a complete release list'))
    return found


def _lint_installed_versions(python):
    venv = Path(python).parent.parent
    sites = list(venv.glob('lib/python*/site-packages')) + [venv / 'Lib' / 'site-packages']
    found = {}
    for site in sites:
        if not site.is_dir():
            continue
        for dist in site.glob('*.dist-info'):
            metadata = dist / 'METADATA'
            try:
                text = metadata.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            name = version = ''
            for line in text.splitlines():
                if not name and line.startswith('Name:'):
                    name = line.split(':', 1)[1].strip()
                elif not version and line.startswith('Version:'):
                    version = line.split(':', 1)[1].strip()
                if name and version:
                    break
            if name:
                found[deploy_integrate_shared_normalize_name(name)] = version
    return found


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


def _lint_current_generation_stamp(data):
    current = data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK
    try:
        if not current.is_symlink():
            return ''
        return Path(os.readlink(current)).name
    except OSError:
        return ''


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
        package = deploy_integrate_shared_normalize_name(package)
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


def _lint_release_lock_held(data):
    """True while a release holds the lock on the data directory itself."""
    return claude_plugin_release_lock_held(data)


# The one table: name, scope and small rule function. A finding is a stop; no findings is ok.


# ── more machine rules ──

def _lint_rule_no_bak_units(context):
    """No `*.bak*` file beside our units: the release renders units, a hand edit leaves one."""
    unit_dir = _lint_unit_dir()
    try:
        entries = sorted(unit_dir.iterdir())
    except OSError:
        return []
    declared = _lint_declared_units(context)
    found = []
    for path in entries:
        if not (path.is_file() and '.bak' in path.name):
            continue
        base = path.name.split('.bak', 1)[0]
        if base not in declared:
            continue
        found.append(_lint_finding(
            str(path),
            f'backup file {path.name} beside unit {base or "?"!r}',
            'remove the backup: the release renders the unit from its record'))
    return found


def _lint_rule_plugin_copies_within_keep(context):
    """Not more old plugin copies than the documented number; report only, never delete."""
    from clacoto.deploy_.deploy_plugin_cache import (
        DEPLOY_PLUGIN_CACHE_KEEP_OTHERS,
        deploy_plugin_cache_installed_paths,
    )
    home = context['claude_home']
    cache = Path(home) / 'plugins' / 'cache'
    if not cache.is_dir():
        return []
    protected, _note = deploy_plugin_cache_installed_paths(home)
    if protected is None:
        return []
    found = []
    for market in sorted(p for p in cache.iterdir() if p.is_dir()):
        for plugin in sorted(p for p in market.iterdir() if p.is_dir()):
            versions = [one for one in plugin.iterdir() if one.is_dir()]
            rest = [one for one in versions
                    if one.resolve() not in protected]
            if len(rest) > DEPLOY_PLUGIN_CACHE_KEEP_OTHERS:
                found.append(_lint_finding(
                    str(plugin),
                    f'{len(rest)} old copies of {market.name}/{plugin.name} stay in the '
                    f'plugin cache (documented keep: {DEPLOY_PLUGIN_CACHE_KEEP_OTHERS})',
                    'run the cache gc: the lint only reports, it never deletes'))
    return found


def _lint_rule_registry_rows_have_folder(context):
    """Every registry row's install folder exists."""
    from clacoto.deploy_.deploy_plugin import deploy_plugin_registry_file
    registry = deploy_plugin_registry_file(context['claude_home'])
    if registry is None:
        return []
    try:
        with open(registry, encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError) as bad:
        return [_lint_finding(str(registry), f'installed plugin registry unreadable: {bad}',
                              'repair the plugin registry')]
    plugins = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return []
    found = []
    for key in sorted(plugins):
        entries = plugins[key]
        if isinstance(entries, dict):
            entries = [entries]
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            install = str(entry.get('installPath') or '').strip()
            if install and not Path(install).is_dir():
                found.append(_lint_finding(
                    str(registry), f'installed plugin copy {key!r} folder is gone: {install}',
                    'reinstall the plugin, or drop the registry row'))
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


def _lint_rule_no_dropin_changes_execstart(context):
    """No drop-in of our units changes ExecStart: the record renders the unit."""
    unit_dir = _lint_unit_dir()
    found = []
    for unit in sorted(_lint_declared_units(context)):
        if not unit.endswith('.service'):
            continue
        drop_dir = unit_dir / f'{unit}.d'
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
                    found.append(_lint_finding(
                        str(conf), f'drop-in {conf.name} sets ExecStart for {unit}',
                        'remove the drop-in, or render its command into the record'))
                    break
    return found


def _lint_rule_no_masked_unit(context):
    """No masked unit of ours: a link to /dev/null the release must not unmask."""
    unit_dir = _lint_unit_dir()
    found = []
    for unit in sorted(_lint_declared_units(context)):
        path = unit_dir / unit
        try:
            if path.is_symlink() and os.readlink(path) == '/dev/null':
                found.append(_lint_finding(
                    str(path), f'unit {unit} is masked (linked to /dev/null)',
                    'unmask the unit, or remove it from the release'))
        except OSError:
            continue
    return found


def _lint_rule_one_core_data_folder(context):
    """One folder under `plugins/data` holds the core's environments, not several.

    Only the core keeps environments (`venvs/`, or `venv/` of an old install) in its data
    folder. An extension's own folder starts with `clacoto-` too, so the name says nothing.
    """
    home = context['claude_home']
    plugins = Path(home) / 'plugins' / 'data'
    try:
        folders = sorted(p.name for p in plugins.iterdir()
                         if (p.name == 'clacoto' or p.name.startswith('clacoto-'))
                         and ((p / 'venvs').is_dir() or (p / 'venv').is_dir()))
    except OSError:
        return []
    if len(folders) <= 1:
        return []
    return [_lint_finding(
        str(plugins),
        f'{len(folders)} data folders hold core environments: {", ".join(folders)}',
        'find which one the services and the registry use before touching the others')]


def _lint_rule_current_moved_only_by_release(context):
    """`current` was moved only by a release: its list is live, or a release is in flight."""
    data = context['data']
    stamp = _lint_current_generation_stamp(data)
    if not stamp:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_VENVS_DIR / DEPLOY_SHIP_CURRENT_LINK),
            'venvs/current is not a relative link to a generation',
            'point venvs/current at a release generation')]
    path = data / DEPLOY_SHIP_RELEASE_DIR / f'{stamp}.json'
    payload = _ship_read_release(path)
    if not payload:
        return [_lint_finding(
            str(path), f'no release list for the current generation {stamp!r}',
            'the link was moved by hand, or by an old hook: release once so the list '
            'carries the generation')]
    result = str(payload.get('result') or '')
    if result == 'live' or (result == 'checked' and _lint_release_lock_held(data)):
        return []
    if result == 'checked':
        return [_lint_finding(
            str(path),
            f'current generation {stamp!r} has release result "checked" without a living '
            'release process — a finished release does not leave current on itself',
            'release again, so current returns to a live generation')]
    return [_lint_finding(
        str(path),
        f'current generation {stamp!r} has release result '
        f'{payload.get("result")!r}, not live — a finished release does not leave '
        'current on itself',
        'release again, so current returns to a live generation')]


def _lint_rule_installed_copies_not_newer_than_list(context):
    """Installed copies are not newer than the release list they run from."""
    data = context['data']
    payload = _ship_current_release(data)
    if not payload:
        return [_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            'no current release list is readable to compare installed copies',
            'release the repository once so the list and plugin copies can be compared')]
    listed = {deploy_integrate_shared_normalize_name(one['name']): one
              for one in payload.get('packages') or []
              if isinstance(one, dict) and one.get('name')}
    try:
        installed = _ship_installed_rows(context['claude_home'], known_names=list(listed))
    except Exception as bad:                         # noqa: BLE001 — a broken registry is a stop
        return [_lint_finding(
            str(context['claude_home']), f'installed plugin registry cannot be read: {bad}',
            'repair the plugin registry before releasing')]
    found = []
    for one in installed:
        if not one.get('name') or one.get('plugin_copy') is False or one.get('subdirectory'):
            continue
        row = listed.get(deploy_integrate_shared_normalize_name(one['name']))
        if not row:
            continue
        installed_key, listed_key = _lint_version_key(one.get('version')), \
            _lint_version_key(row.get('version'))
        if installed_key is not None and listed_key is not None and installed_key > listed_key:
            found.append(_lint_finding(
                str(context['claude_home']),
                f'installed plugin copy {one["name"]!r} is at version '
                f'{one.get("version")!r}, newer than the release list '
                f'{row.get("version")!r} — the environment silently gets the older one',
                'release the plugin copy, then run the update command'))
    return found
