"""Repository rules of deploy lint: version, floors, pins, services and runtime paths.

Search: release lint repository rules, version floors git pins services runtime paths.
Documentation: deploy_lint

Each rule is a small function returning findings; every finding names the file, the fact and the
fix. `git_pins_agree` compares the pin content at rest; the precheck `lock` row
(`deploy_lock_drift`) compares the departing change against its base and owns drift.
"""
import ast
import re
import tomllib
from pathlib import Path

from packaging.version import InvalidVersion, Version
from clacoto.deploy_.deploy_integrate import deploy_integrate_shared_normalize_name
from clacoto.deploy_.deploy_version import deploy_version_places
from clacoto_tools.file_.file_walk import file_walk
from clacoto_tools.git_.git_ref import git_ref_snapshot
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord

# The path tokens a repository can name, and the named exception required by the environment rule.
DEPLOY_LINT_ENV_REF = re.compile(
    r'(?P<env>(?:[^\s"\'`;|&]+/)?'
    r'(?:venvs/[A-Za-z0-9][A-Za-z0-9_.@-]*'
    r'|\.?venv/(?:bin|lib|lib64)(?:/[^\s"\'`;|&]+)?))')
DEPLOY_LINT_GIT_REF = re.compile(r'git\+(?P<url>[^\s#]+?)(?:@(?P<rev>[^\s#]+))?(?:#.*)?$')
DEPLOY_LINT_CHANGELOG_NAMES = ('CHANGELOG', 'CHANGES', 'HISTORY', 'NEWS', 'RELEASES')
DEPLOY_LINT_CHANGELOG_DIRS = ('changelog', 'changelogs', 'releases', 'release-notes')
DEPLOY_LINT_LEGACY_FALLBACK = 'venv/bin/python'
DEPLOY_LINT_LEGACY_FALLBACK_REASON = (
    'docs/rule/deploy_env.md sections 2-3 require the legacy plugin venv/bin/python wrapper '
    'fallback in launchers because it dispatches to the current generation')
DEPLOY_LINT_PLUGIN_DATA_MARKERS = (
    'plugins/data/', 'CLAUDE_PLUGIN_DATA', '$data/', '${data}/', '$base/', '${base}/')


# ── repository rules ──

def _lint_rule_version_agrees(context):
    root = context['repo']
    places = deploy_version_places(root)
    groups = {}
    for one in places:
        groups.setdefault(one['package'], []).append(one)
    found = []
    for package, rows in sorted(groups.items()):
        known = [one for one in rows if one['version']]
        if not known:
            continue
        expected = known[0]
        for one in known[1:]:
            if _lint_versions_equal(one['version'], expected['version']):
                continue
            found.append(_lint_finding(
                one['file'],
                f"{package} version {one['version']} differs from {expected['version']} "
                f"in {expected['file']}",
                'make every declaration of this package carry the same version'))
    return found


def _lint_rule_floors_cover_pins(context):
    root = context['repo']
    floors = _lint_floor_declarations(root)
    pinned = _lint_locked_package_versions(root)
    found = []
    for package, version in sorted(pinned.items()):
        for floor, value, relative in floors.get(package, []):
            low = _lint_version_key(floor)
            high = _lint_version_key(version)
            if low is None or high is None:
                found.append(_lint_finding(
                    relative,
                    f"cannot compare {package} floor {floor} with pinned release {version}",
                    'declare full numeric versions for the floor and the locked package'))
                continue
            if low < high:
                found.append(_lint_finding(
                    relative,
                    f"{package} floor {floor} is lower than the pinned release {version}",
                    f"raise the {package} floor to >={version} and regenerate the lock"))
    return found


def _lint_rule_git_pins_agree(context):
    root = context['repo']
    records, errors = _lint_git_pin_records(root)
    omitted = _lint_no_emit_packages(root)
    found = [error for error in errors]
    by_name = {}
    for one in records:
        by_name.setdefault(one['name'], []).append(one)
        if not re.fullmatch(r'[0-9a-fA-F]{40}', one['rev']):
            found.append(_lint_finding(
                one['file'],
                f"git dependency {one['name']} is pinned to {one['rev'] or 'no commit'}, "
                'not a full 40-character commit',
                'pin the git dependency to a full 40-character commit'))
    for name, rows in sorted(by_name.items()):
        sources = {one['source'] for one in rows}
        if not sources & {'pyproject', 'lock', 'pinned'}:
            continue
        revs = sorted({one['rev'] for one in rows if one['rev']})
        for source, relative in (('pyproject', 'pyproject.toml'),
                                 ('lock', 'uv.lock'),
                                 ('pinned', 'requirements-pinned.txt')):
            if source == 'pinned' and name in omitted:
                continue
            if not any(one['source'] == source for one in rows):
                found.append(_lint_finding(
                    relative,
                    f"git dependency {name} is not named in {relative}",
                    f'pin {name} in {relative} and keep the commit equal to the other two files'))
        if len(revs) > 1:
            for one in rows:
                if one['rev'] in revs and one['rev'] != revs[0]:
                    found.append(_lint_finding(
                        one['file'],
                        f"git dependency {name} names commit {one['rev']}, "
                        f"while another file names {revs[0]}",
                        'name the same full commit in pyproject, uv.lock and '
                        'requirements-pinned.txt'))
    return _lint_unique_findings(found)


def _lint_rule_services_declare_cleanly(context):
    root = context['repo']
    records, found = [], []
    for path in sorted(_lint_service_files(root)):
        relative = _lint_relative(root, path)
        rows, error = _lint_service_records(path)
        if error:
            found.append(_lint_finding(relative, error,
                                       'make every ServiceRecord literal and valid'))
        records.extend(one for one in rows if one.get('record') is not None)
    seen_name, seen_port = {}, {}
    for row in records:
        name, relative, record = row['name'], row['file'], row['record']
        if name in seen_name:
            found.append(_lint_finding(
                relative,
                f"service name {name!r} is declared again (first in {seen_name[name]})",
                'give each service a unique name'))
        else:
            seen_name[name] = relative
        if record.port:
            if record.port in seen_port:
                found.append(_lint_finding(
                    relative,
                    f"service port {record.port} is declared again (first in "
                    f"{seen_port[record.port]})",
                    'give each service a unique port'))
            else:
                seen_port[record.port] = relative
    declared = {f'{row["name"]}.service' for row in records}
    declared |= {f'{row["name"]}.timer' for row in records}
    for row in records:
        for unit in row['record'].replaces:
            if unit in declared:
                found.append(_lint_finding(
                    row['file'],
                    f"service {row['name']!r} replaces declared service unit {unit}",
                    'replaces names only units no declared service owns'))
    return found


def _lint_rule_runtime_paths_only_current(context):
    root = context['repo']
    found = []
    for path in _lint_service_files(root):
        relative = _lint_relative(root, path)
        rows, _error = _lint_service_records(path)
        for row in rows:
            record = row.get('record')
            if record is None:
                continue
            for field in ('name', 'description', 'health', 'schedule'):
                value = getattr(record, field)
                bad = _lint_runtime_env_references(value, 'service')
                if bad:
                    found.append(_lint_finding(
                        relative,
                        f"service {record.name!r} field {field!r} points at {bad[0]}",
                        'name the console script and the stable venvs/current path'))
            for key, value in dict(record.env).items():
                bad = _lint_runtime_env_references(value, 'service')
                if bad:
                    found.append(_lint_finding(
                        relative,
                        f"service {record.name!r} env {key!r} points at {bad[0]}",
                        'leave environment paths out of the service record'))
            bad = _lint_runtime_env_references(record.command, 'service')
            if bad:
                found.append(_lint_finding(
                    relative,
                    f"service {record.name!r} command points at {bad[0]}",
                    'name the console script, not an environment path'))
    for path in _lint_runtime_files(root):
        relative = _lint_relative(root, path)
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError as bad:
            found.append(_lint_finding(relative, f'cannot read runtime file: {bad}',
                                       'make the file readable'))
            continue
        low = path.name.lower()
        for number, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith('#'):
                continue
            kind = 'unit' if low.endswith(('.service', '.timer', '.service.tmpl',
                                            '.timer.tmpl')) else 'script'
            bad = _lint_runtime_env_references(line, kind)
            if bad:
                found.append(_lint_finding(
                    relative,
                    f"line {number} points outside venvs/current at {bad[0]}",
                    'use the stable venvs/current path'))
    for path in _lint_setting_files(root):
        relative = _lint_relative(root, path)
        for key, value, line in _lint_setting_defaults(path):
            bad = _lint_runtime_env_references(value, 'setting')
            if bad:
                found.append(_lint_finding(
                    relative,
                    f"setting {key!r} default on line {line} points outside venvs/current "
                    f"at {bad[0]}",
                    'leave environment paths out of setting defaults'))
    return _lint_unique_findings(found)


def _lint_rule_unreleased_version_has_entry(context):
    root = context['repo']
    found = []
    tags = sorted(ref[len('refs/tags/'):] for ref in git_ref_snapshot(root)
                  if ref.startswith('refs/tags/'))
    changelog = _lint_changelog_files(root)
    for package, name, current, tag_pattern in _lint_packages(root):
        versions = []
        for tag in tags:
            match = re.fullmatch(tag_pattern, tag)
            if match:
                key = _lint_version_key(match.group(1))
                if key is not None:
                    versions.append((key, match.group(1), tag))
        if not versions or not current:
            continue
        newest = max(versions, key=lambda one: one[0])
        if _lint_versions_equal(newest[1], current):
            continue
        if not changelog:
            continue
        token = re.compile(r'(?<![\w.])' + re.escape(current) + r'(?![\w.])')
        if any(_lint_file_mentions(one, token) for one in changelog):
            continue
        target = _lint_changelog_target(changelog, root)
        found.append(_lint_finding(
            _lint_relative(root, target),
            f"package {name!r} version {current} differs from its newest tag "
            f"{newest[2]} and no changelog or release entry names {current}",
            f"add an entry for {current} to {target.name}"))
    return found



# ── repository helpers ──

def _lint_finding(file, fact, fix):
    return {'file': str(file), 'fact': str(fact), 'fix': str(fix)}


def _lint_unique_findings(found):
    seen, out = set(), []
    for one in found:
        key = (one.get('file'), one.get('fact'), one.get('fix'))
        if key not in seen:
            seen.add(key)
            out.append(one)
    return out


def _lint_relative(root, path):
    try:
        return str(Path(path).relative_to(root))
    except ValueError:
        return str(path)


def _lint_version_key(text):
    try:
        return Version(str(text or '').strip())
    except InvalidVersion:
        return None


def _lint_versions_equal(left, right):
    first, second = _lint_version_key(left), _lint_version_key(right)
    if first is None or second is None:
        return str(left or '').strip() == str(right or '').strip()
    return first == second


def _lint_floor_declarations(root):
    found = {}
    sources = []
    for relative in ('pyproject.toml', 'clacoto-tools/pyproject.toml'):
        path = root / relative
        if not path.is_file():
            continue
        try:
            data = tomllib.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        project = data.get('project') if isinstance(data, dict) else None
        if not isinstance(project, dict):
            continue
        for value in project.get('dependencies') or []:
            sources.append((relative, str(value)))
        optional = project.get('optional-dependencies')
        if isinstance(optional, dict):
            for rows in optional.values():
                for value in rows or []:
                    sources.append((relative, str(value)))
    for path in sorted(root.glob('requirements*.txt')):
        if path.name == 'requirements-pinned.txt':
            continue
        relative = _lint_relative(root, path)
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        for line in lines:
            sources.append((relative, line))
    pattern = re.compile(
        r'(?i)^(clacoto(?:-tools)?)(?:\[[^\]]*\])?\s*(?:>=|~=|==)\s*([0-9][\w.]*)')
    for relative, text in sources:
        line = re.split(r'\s+#', text.strip(), maxsplit=1)[0].strip()
        match = pattern.match(line)
        if match:
            found.setdefault(deploy_integrate_shared_normalize_name(match.group(1)), []).append(
                (match.group(2), relative, relative))
    return found


def _lint_locked_package_versions(root):
    found = {}
    targets = ('clacoto', 'clacoto-tools')

    def add(name, value):
        name = deploy_integrate_shared_normalize_name(name)
        if name in targets and value:
            found.setdefault(name, []).append(str(value))

    path = root / 'uv.lock'
    if path.is_file():
        try:
            data = tomllib.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        for one in data.get('package') or []:
            if isinstance(one, dict) and one.get('version'):
                add(one.get('name'), one.get('version'))
    for path in sorted(root.glob('requirements*.txt')):
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        for line in lines:
            line = re.split(r'\s+#', line.strip(), maxsplit=1)[0].strip()
            match = re.match(
                r'(?i)^(clacoto(?:-tools)?)(?:\[[^\]]*\])?\s*==\s*([0-9][\w.]*)', line)
            if match:
                add(match.group(1), match.group(2))
    out = {}
    for name, values in found.items():
        valid = [one for one in values if _lint_version_key(one) is not None]
        out[name] = max(valid, key=_lint_version_key) if valid else values[0]
    return out

def _lint_git_pin_records(root):
    records, errors = [], []
    pyproject = root / 'pyproject.toml'
    if pyproject.is_file():
        try:
            data = tomllib.loads(pyproject.read_text(encoding='utf-8'))
        except (OSError, ValueError) as bad:
            errors.append(_lint_finding('pyproject.toml', f'cannot read pyproject.toml: {bad}',
                                        'fix pyproject.toml so its git pins can be read'))
            data = {}
        sources = ((data.get('tool') or {}).get('uv') or {}).get('sources') \
            if isinstance(data, dict) else None
        if isinstance(sources, dict):
            for name, raw in sorted(sources.items()):
                rows = raw if isinstance(raw, list) else [raw]
                for row in rows:
                    if not isinstance(row, dict) or not row.get('git'):
                        continue
                    records.append({
                        'name': deploy_integrate_shared_normalize_name(name), 'rev': str(row.get('rev') or ''),
                        'file': 'pyproject.toml', 'source': 'pyproject'})
        project = data.get('project') if isinstance(data, dict) else None
        if isinstance(project, dict):
            values = list(project.get('dependencies') or [])
            optional = project.get('optional-dependencies')
            if isinstance(optional, dict):
                for rows in optional.values():
                    values.extend(rows or [])
            for value in values:
                one = _lint_direct_dep(str(value))
                if one:
                    records.append({**one, 'file': 'pyproject.toml',
                                    'source': 'pyproject'})
    lock = root / 'uv.lock'
    if lock.is_file():
        try:
            data = tomllib.loads(lock.read_text(encoding='utf-8'))
        except (OSError, ValueError) as bad:
            errors.append(_lint_finding('uv.lock', f'cannot read uv.lock: {bad}',
                                        'fix uv.lock so its git pins can be read'))
            data = {}
        for one in data.get('package') or []:
            if not isinstance(one, dict):
                continue
            source = one.get('source')
            if not isinstance(source, dict) or not source.get('git'):
                continue
            records.append({
                'name': deploy_integrate_shared_normalize_name(one.get('name')),
                'rev': _lint_url_rev(str(source.get('git') or '')),
                'file': 'uv.lock', 'source': 'lock'})
    for path in sorted(root.glob('requirements*.txt')):
        relative = _lint_relative(root, path)
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        for line in lines:
            one = _lint_direct_dep(line, direct=True)
            if not one:
                continue
            records.append({**one, 'file': relative,
                            'source': 'pinned' if path.name == 'requirements-pinned.txt'
                            else 'requirements'})
    return records, errors


def _lint_no_emit_packages(root):
    """Packages the uv export header says it deliberately leaves out of the export."""
    path = root / 'requirements-pinned.txt'
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return set()
    found = set()
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith('#'):
            break
        for match in re.finditer(
                r'--no-emit-package(?:=|\s+)([A-Za-z0-9][A-Za-z0-9._-]*)', stripped):
            found.add(deploy_integrate_shared_normalize_name(match.group(1)))
    return found


def _lint_direct_dep(text, direct=False):
    line = re.split(r'\s+#', text.strip(), maxsplit=1)[0].strip()
    line = re.split(r'\s+--', line, maxsplit=1)[0].strip()
    line = line.split(';', 1)[0].strip()
    if not line or line.startswith('#'):
        return None
    name = ''
    match = re.match(r'^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*@\s*(?P<url>git\+.+)$',
                     line)
    if match:
        name = match.group('name')
        url = match.group('url')
    elif direct and line.startswith('git+'):
        url = line
        name = url
    else:
        return None
    url = url.split('#', 1)[0]
    rev = ''
    if '@' in url:
        url, rev = url.rsplit('@', 1)
    return {'name': deploy_integrate_shared_normalize_name(name), 'rev': rev}


def _lint_url_rev(text):
    value = str(text or '')
    match = re.search(r'[?&]rev=([^&#]+)', value)
    if match:
        return match.group(1)
    if '#' in value:
        return value.rsplit('#', 1)[1]
    base = value.split('?', 1)[0]
    if '@' in base:
        return base.rsplit('@', 1)[1]
    return ''


def _lint_prune_source(path):
    name = Path(path).name
    return name in ('docs', 'tests') or name.endswith('.egg-info')


def _lint_service_files(root):
    return [path for path in file_walk(root, suffixes=('.py',), prune=_lint_prune_source)
            if path.name == 'service.py' and path.parent.name == 'service_']


def _lint_service_records(path):
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError) as bad:
        return [], f'service file cannot be parsed: {bad}'
    rows = []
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
            record = ServiceRecord(**fields)
        except Exception as bad:                     # noqa: BLE001 — a broken record is a finding
            rows.append({
                'name': str(fields.get('name') or '<unreadable>'),
                'file': str(path), 'record': None,
                'error': f'service record cannot be loaded: {bad}'})
            continue
        rows.append({'name': record.name, 'file': str(path), 'record': record})
    if not rows:
        return [], 'service file declares no ServiceRecord'
    broken = [row for row in rows if row.get('record') is None]
    return rows, '; '.join(one['error'] for one in broken) if broken else ''


def _lint_env_value(raw):
    value = str(raw or '').strip('\'"`').rstrip('),}')
    if '=' in value and not value.startswith('='):
        value = value.rsplit('=', 1)[1]
    return value.strip('\'"`')


def _lint_env_parts(value):
    return [part for part in str(value or '').replace('\\', '/').split('/') if part]


def _lint_env_is_current(value):
    clean = str(value or '').rstrip('/')
    return clean == 'venvs/current' or clean.endswith('/venvs/current')


def _lint_env_is_legacy_wrapper(value):
    text = str(value or '')
    if text == DEPLOY_LINT_LEGACY_FALLBACK or text.endswith('/' + DEPLOY_LINT_LEGACY_FALLBACK):
        return True
    return bool(re.search(r'(?:^|/)venv/bin/python3(?:\.[0-9]+)?$', text))


def _lint_env_is_plugin_data(value):
    text = str(value or '')
    return any(marker in text for marker in DEPLOY_LINT_PLUGIN_DATA_MARKERS)


def _lint_env_is_home(value):
    text = str(value or '')
    if text.startswith(('~/', '$HOME/', '${HOME}/', '/root/')):
        return True
    if re.match(r'^/(?:home|Users)/[^/]+/', text):
        return True
    home = str(Path.home().expanduser()).rstrip('/')
    return bool(home) and (text == home or text.startswith(home + '/'))


def _lint_env_is_runtime(value):
    if '.venv' in _lint_env_parts(value):
        return False
    return _lint_env_is_plugin_data(value) or _lint_env_is_home(value)


def _lint_env_references(text):
    out = []
    for match in DEPLOY_LINT_ENV_REF.finditer(str(text or '')):
        env = match.group('env').strip('\'"`').rstrip('),}')
        if _lint_env_is_current(_lint_env_value(env)):
            continue
        out.append(env)
    return out


def _lint_runtime_env_references(text, kind):
    out = []
    for match in DEPLOY_LINT_ENV_REF.finditer(str(text or '')):
        env = match.group('env').strip('\'"`').rstrip('),}')
        value = _lint_env_value(env)
        if _lint_env_is_current(value) or not _lint_env_is_runtime(value):
            continue
        if (kind == 'script' and _lint_env_is_legacy_wrapper(value)
                and _lint_env_is_plugin_data(value)):
            continue
        out.append(env)
    return out


def _lint_runtime_files(root):
    found = []
    for path in file_walk(root, prune=_lint_prune_source):
        relative = _lint_relative(root, path)
        if path.name.endswith(('_test.py', '.pyc')):
            continue
        low = path.name.lower()
        if low.endswith(('.service', '.timer', '.service.tmpl', '.timer.tmpl')):
            found.append(path)
        elif low.endswith(('.sh', '.bash')):
            found.append(path)
        elif any(part in ('bin', 'scripts') for part in Path(relative).parts):
            try:
                head = path.read_bytes()[:2]
            except OSError:
                continue
            if head == b'#!':
                found.append(path)
    return sorted(set(found))


def _lint_setting_files(root):
    return [path for path in file_walk(root, suffixes=('.py',), prune=_lint_prune_source)
            if path.name == 'settings.py' and path.parent.name == 'settings_']


def _lint_setting_defaults(path):
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError):
        return []
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else \
            func.attr if isinstance(func, ast.Attribute) else ''
        if name != 'ConfigSetting':
            continue
        fields = {}
        for keyword in node.keywords:
            if keyword.arg in ('key', 'default'):
                try:
                    fields[keyword.arg] = ast.literal_eval(keyword.value)
                except (ValueError, SyntaxError):
                    continue
        default = fields.get('default')
        if isinstance(default, str):
            found.append((str(fields.get('key') or '<unknown>'), default, node.lineno))
    return found


def _lint_prune_changelog(path):
    name = Path(path).name
    return name in ('venvs',) or name.endswith('.egg-info')


def _lint_changelog_files(root):
    found = []
    for path in file_walk(root, prune=_lint_prune_changelog):
        relative = path.relative_to(root)
        in_changelog_dir = any(part.lower() in DEPLOY_LINT_CHANGELOG_DIRS
                               for part in relative.parts[:-1])
        upper = path.name.upper()
        if in_changelog_dir or any(upper.startswith(prefix)
                                   for prefix in DEPLOY_LINT_CHANGELOG_NAMES):
            if path.is_file():
                found.append(path)
    return found


def _lint_file_mentions(path, token):
    try:
        return bool(token.search(path.read_text(encoding='utf-8', errors='replace')))
    except OSError:
        return False


def _lint_changelog_target(changelog, root):
    for one in changelog:
        if one.parent == root:
            return one
    return changelog[0]


def _lint_packages(root):
    places = deploy_version_places(root)
    core_name, core_version = 'clacoto', ''
    tools_name, tools_version = 'clacoto-tools', ''
    for one in places:
        if one['package'] == 'core' and one['version'] and not core_version:
            core_version = one['version']
        elif one['package'] == 'tools' and one['version'] and not tools_version:
            tools_version = one['version']
    try:
        data = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))
        project = data.get('project') if isinstance(data, dict) else None
        if isinstance(project, dict) and project.get('name'):
            core_name = str(project['name'])
    except (OSError, ValueError):
        pass
    try:
        data = tomllib.loads((root / 'clacoto-tools' / 'pyproject.toml')
                             .read_text(encoding='utf-8'))
        project = data.get('project') if isinstance(data, dict) else None
        if isinstance(project, dict) and project.get('name'):
            tools_name = str(project['name'])
    except (OSError, ValueError):
        pass
    out = [('core', core_name, core_version,
            rf'(?:{re.escape(core_name)}-)?v(\d+\.\d+\.\d+)')]
    if tools_version:
        out.append(('tools', tools_name, tools_version,
                    rf'{re.escape(tools_name)}-v(\d+\.\d+\.\d+)'))
    return out


