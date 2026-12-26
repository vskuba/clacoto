"""Repository rules of deploy lint: version, floors, pins, services and runtime paths.

Search: release lint repository rules, version floors git pins services runtime paths.
Documentation: deploy_lint

Each rule is a small function returning findings; every finding names the file, the fact and the
fix. `git_pins_agree` compares the pin content at rest; the precheck `lock` row
(`deploy_lock_drift`) compares the departing change against its base and owns drift.
"""
import ast
import dataclasses
import json
import re
import tomllib
from pathlib import Path

from packaging.version import InvalidVersion, Version
from clacoto.deploy_.deploy_dependent import deploy_dependent_roots
from clacoto.deploy_.deploy_integrate import deploy_integrate_shared_normalize_name
from clacoto.deploy_.deploy_version import deploy_version_places
from clacoto_tools.config_.config_root import config_root_main_root
from clacoto_tools.file_.file_walk import file_walk
from clacoto_tools.git_.git_command import git_command_ask, git_command_run
from clacoto_tools.git_.git_ref import (
    git_ref_default_branch,
    git_ref_is_ancestor,
    git_ref_snapshot,
)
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


# The deploy rule pages that carry the id/rule/holder tables, and the deploy_ship rows that
# may hold a rule. The pages are only checked in repositories that have at least one rule page.
DEPLOY_LINT_RULE_PAGES = (
    'docs/rule/deploy.md',
    'docs/rule/deploy_env.md',
    'docs/guide/deploy_ship.md',
)
DEPLOY_LINT_SHIP_STEPS = (
    'integrate', 'push', 'pattern_lock', 'lock', 'release_list', 'build', 'check', 'switch', 'restart',
    'live_check', 'publish', 'rollback', 'pins', 'bump', 'data_dir',
)


# ── repository rules ──

# The profile keys that used to carry commands or an interpreter: one launcher runs every test,
# so the profile keeps only data (identity, base_repo, conventions).
DEPLOY_LINT_TEST_COMMAND_KEYS = (
    'test', 'precheck', 'lint', 'smoke', 'dependent_tests', 'dependent_python')
# A worker count or memory limit typed into a command, a conftest or pytest options: the
# launcher reads tests.workers, tests.memory_limit_mb and tests.dist from the settings.
DEPLOY_LINT_TEST_HARDCODED = (
    (re.compile(r'(^|\s)-n\s*\d+\b'), 'a worker count'),
    (re.compile(r'--numprocesses(?:=|\s+)\d+\b'), 'a worker count'),
    (re.compile(r'--dist(?:=|\s+)\S+'), 'a distribution mode'),
    (re.compile(r'MemoryMax\s*=|CLACOTO_TESTS_MEMORY_LIMIT_MB'), 'a memory limit'),
    (re.compile(r'memory_limit_mb'), 'a memory limit'),
)
DEPLOY_LINT_PYTEST_OPTION_FILES = (
    'pyproject.toml', 'pytest.ini', 'setup.cfg', 'tox.ini')


def _lint_rule_tests_started_uniformly(context):
    """No test command in the profile and no worker/memory literal in a command or conftest."""
    root = Path(context['repo'])
    found = []
    profile = root / '.clacoto' / 'dsh.json'
    if profile.is_file():
        relative = _lint_relative(root, profile)
        try:
            data = json.loads(profile.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            for key in DEPLOY_LINT_TEST_COMMAND_KEYS:
                if key not in data:
                    continue
                found.append(_lint_finding(
                    relative,
                    f'the profile carries a `{key}` command; one launcher starts every test',
                    f'remove `{key}` from the profile; declare test files in '
                    f'[tool.clacoto.tests] tests and values in pyproject.toml, '
                    f'let deploy_.deploy_tests run them'))
            for key, value in data.items():
                if key in DEPLOY_LINT_TEST_COMMAND_KEYS or not isinstance(value, str):
                    continue
                for pattern, name in DEPLOY_LINT_TEST_HARDCODED:
                    if pattern.search(value):
                        found.append(_lint_finding(
                            relative,
                            f'`{key}` hard-codes {name} in a command',
                            'remove the literal; tests.workers, tests.memory_limit_mb '
                            'and tests.dist in the settings are the one source'))
    spots = []
    for name in ('conftest.py',):
        spots.extend(root.rglob(name))
    spots.extend(root / one for one in DEPLOY_LINT_PYTEST_OPTION_FILES
                 if (root / one).is_file())
    for path in sorted(set(spots)):
        try:
            rel_parts = path.relative_to(root).parts
        except ValueError:
            continue
        if '.git' in rel_parts or any(part in ('node_modules', '.venv') for part in rel_parts):
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except OSError:
            continue
        relative = _lint_relative(root, path)
        skip = set()
        if path.name == 'conftest.py':
            try:
                tree = ast.parse(text)
            except SyntaxError:
                tree = None
            if tree is not None:
                for node in ast.walk(tree):
                    if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                         ast.AsyncFunctionDef)):
                        body = getattr(node, 'body', [])
                        if body and isinstance(body[0], ast.Expr) and isinstance(
                                body[0].value, ast.Constant) and isinstance(
                                body[0].value.value, str):
                            skip.update(range(body[0].lineno, body[0].end_lineno + 1))
        for lineno, line in enumerate(text.splitlines(), 1):
            if lineno in skip:
                continue
            code = line.split('#', 1)[0] if path.name == 'conftest.py' else line
            for pattern, name in DEPLOY_LINT_TEST_HARDCODED:
                if pattern.search(code):
                    found.append(_lint_finding(
                        f'{relative}:{lineno}',
                        f'hard-codes {name} in a test file or pytest option',
                        'remove the literal; tests.workers, tests.memory_limit_mb and '
                        'tests.dist in the settings are the one source'))
    return found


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


def _lint_rule_packages_declare_checks_and_data(context):
    root = Path(context['repo'])
    found = []
    for pyproject in _lint_package_pyprojects(root):
        relative = _lint_relative(root, pyproject)
        try:
            data = tomllib.loads(pyproject.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        project = data.get('project') if isinstance(data, dict) else None
        if not isinstance(project, dict):
            continue
        name = str(project.get('name') or '').strip()
        if not name:
            continue
        points = project.get('entry-points')
        points = points if isinstance(points, dict) else {}
        has_check = _lint_package_records(points.get('clacoto.checks'),
                                          '.check_.checks', 'CHECKS')
        has_data = _lint_package_records(points.get('clacoto.data'),
                                         '.data_.data', 'DATA')
        if _lint_package_commands(project) and not has_check:
            found.append(_lint_finding(
                relative,
                f'package {name!r} has commands but declares no check',
                'declare clacoto.checks -> <package>.check_.checks:CHECKS with at least '
                'one CheckRecord naming a command, a time limit and a good answer'))
        if _lint_package_writes_data(pyproject.parent, name) and not has_data:
            found.append(_lint_finding(
                relative,
                f'package {name!r} writes data but declares no data record',
                'declare clacoto.data -> <package>.data_.data:DATA with the kept files '
                'or folders, the new write command and the previous read command'))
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
    records, errors, dynamic = [], [], False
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
        # `dynamic` dependencies stand in the requirement files the build reads: those files
        # ARE the lists of pyproject.
        dynamic = bool({'dependencies', 'optional-dependencies'}
                       & set((data.get('project') or {}).get('dynamic') or []))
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
                            else 'pyproject' if dynamic else 'requirements'})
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


def _lint_package_pyprojects(root):
    paths = [root / 'pyproject.toml', root / 'clacoto-tools' / 'pyproject.toml']
    try:
        for child in root.iterdir():
            if child.is_dir() and not child.name.startswith('.') \
                    and child.name not in ('clacoto-tools', 'docs', 'tests'):
                paths.append(child / 'pyproject.toml')
    except OSError:
        pass
    return sorted({path for path in paths if path.is_file()})


def _lint_package_records(points, suffix, attr):
    if not isinstance(points, dict):
        return False
    for value in points.values():
        if not isinstance(value, str):
            continue
        module, sep, name = value.partition(':')
        if sep and name == attr and module.endswith(suffix) \
                and len(module.split('.')) >= 3:
            return True
    return False


def _lint_package_commands(project):
    scripts = project.get('scripts')
    gui_scripts = project.get('gui-scripts')
    return bool(scripts) or bool(gui_scripts)


def _lint_package_writes_data(package_dir, name):
    package = deploy_integrate_shared_normalize_name(name)
    candidates = [package_dir / 'src' / package, package_dir / package]
    roots = [one for one in candidates if one.is_dir()]
    if not roots:
        return False
    for package_root in roots:
        for path in file_walk(package_root, suffixes=('.py',), prune=_lint_prune_source):
            if path.parent.name == 'settings_' and path.name == 'settings.py':
                return True
            try:
                text = path.read_text(encoding='utf-8')
            except OSError:
                continue
            if any(token in text for token in (
                    'config_setting_set', 'clacoto_journal_append',
                    'outcome_store_trusted_save', 'tool_usage_log',
                    'outcome_draft_note', '.clacoto/memory',
                    '.cache/clacoto/journal')):
                return True
    return False


def _lint_service_files(root):
    return [path for path in file_walk(root, suffixes=('.py',), prune=_lint_prune_source)
            if path.name == 'service.py' and path.parent.name == 'service_']


_LINT_SERVICE_FIELDS = tuple(field.name for field in dataclasses.fields(ServiceRecord))
_LINT_SERVICE_UNREADABLE = object()


def _lint_service_objects(path):
    """A `ServiceRecord(...)` call per record, with its fields parsed from the AST."""
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    except (OSError, SyntaxError, UnicodeError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _lint_service_call_name(node.func):
            continue
        row = {'line': node.lineno}
        for field in _LINT_SERVICE_FIELDS:
            row[field] = None
        for index, arg in enumerate(node.args):
            if index < len(_LINT_SERVICE_FIELDS):
                row[_LINT_SERVICE_FIELDS[index]] = _lint_service_literal(arg)
        extras = []
        for keyword in node.keywords:
            if keyword.arg in _LINT_SERVICE_FIELDS:
                row[keyword.arg] = _lint_service_literal(keyword.value)
            else:
                extras.append(keyword.arg)
        if len(node.args) > len(_LINT_SERVICE_FIELDS):
            extras.append(f'{len(node.args) - len(_LINT_SERVICE_FIELDS)} positional argument(s)')
        unreadable = [field for field in _LINT_SERVICE_FIELDS
                      if row[field] is _LINT_SERVICE_UNREADABLE]
        if unreadable:
            out.append((row, None, 'unreadable value for ' + ', '.join(unreadable)))
            continue
        if extras:
            out.append((row, None, f'unknown field(s): {", ".join(extras)}'))
            continue
        fields = {field: row[field] for field in _LINT_SERVICE_FIELDS
                  if row[field] is not None}
        try:
            out.append((row, ServiceRecord(**fields), ''))
        except Exception as err:  # noqa: BLE001 — a broken record is a finding
            out.append((row, None, str(err)))
    return out


def _lint_service_call_name(func):
    if isinstance(func, ast.Name):
        return func.id == 'ServiceRecord'
    if isinstance(func, ast.Attribute):
        return func.attr == 'ServiceRecord'
    return False


def _lint_service_literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, SyntaxError):
        return _LINT_SERVICE_UNREADABLE


def _lint_service_records(path):
    """Read every ServiceRecord literal without importing the service module.

    Returns `(rows, error)`: each row carries `name`, `file`, `record` and, for a broken
    one, `error`. An unreadable value is a finding, never dropped from the record.
    """
    rows = []
    for row, record, error in _lint_service_objects(path):
        entry = {
            'name': row['name'] if isinstance(row.get('name'), str) else '<unreadable>',
            'file': str(path), 'record': record,
        }
        if error:
            entry['error'] = f'service record cannot be loaded: {error}'
        rows.append(entry)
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




# The API level at which each frozen name was frozen, from the commit that first
# carried the spelling in `clacoto_api.py` (level 1: the initial frozen set).
_LINT_API_LEVELS = {
    1: (
        'clacoto.clacoto.clacoto_api:CLACOTO_API_LEVEL',
        'clacoto.clacoto.clacoto_api:CLACOTO_API_NAMES',
        'clacoto.clacoto.clacoto_api:clacoto_api_check',
        'clacoto.clacoto.clacoto_extensions:CLACOTO_BASE_VERSION',
        'clacoto.clacoto.clacoto_extensions:CLACOTO_EXTENSIONS_CONTRACT',
        'clacoto.clacoto.clacoto_extensions:CLACOTO_EXTENSIONS_GROUP',
        'clacoto.clacoto.clacoto_extensions:clacoto_extensions',
        'clacoto.clacoto.clacoto_extensions:clacoto_extensions_report',
        'clacoto.clacoto.clacoto_extensions:clacoto_extensions_tool_roots',
        'clacoto.clacoto.clacoto_versions:clacoto_versions',
        'clacoto.claude_.session.claude_session_transcript:CLAUDE_SESSION_TRANSCRIPT_HOMES',
        'clacoto.claude_.session.claude_session_transcript:CLAUDE_SESSION_TRANSCRIPT_ROOT',
        'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_cwd',
        'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_index',
        'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_pass',
        'clacoto.claude_.session.claude_session_transcript:claude_session_transcript_path',
        'clacoto.tool_.tool_usage:TOOL_USAGE_FILE',
        'clacoto.tool_.tool_usage_decisions:TOOL_USAGE_DECISIONS_VERSION',
        'clacoto.tool_.tool_usage_decisions:TOOL_USAGE_SIGNALS_VERSION',
        'clacoto.tool_.tool_usage_session:tool_usage_session_counts',
    ),
    2: (
        'clacoto.clacoto.clacoto_machine:clacoto_machine_refresh',
        'clacoto.clacoto.clacoto_machine:clacoto_machine_stamp',
    ),
    3: (
        'clacoto.clacoto.clacoto_report:CLACOTO_REPORT_ACTIONS',
        'clacoto.clacoto.clacoto_report:clacoto_report_action',
        'clacoto.clacoto.clacoto_report:clacoto_report_actions',
        'clacoto.clacoto.clacoto_report:clacoto_report_default_interval',
        'clacoto.clacoto.clacoto_report:clacoto_report_memory_edit',
        'clacoto.clacoto.clacoto_report:clacoto_report_memory_forget',
        'clacoto.clacoto.clacoto_report:clacoto_report_model',
        'clacoto.clacoto.clacoto_report:clacoto_report_model_cached',
        'clacoto.clacoto.clacoto_report:clacoto_report_page_refresh_s',
        'clacoto.clacoto.clacoto_report:clacoto_report_recipe_dismiss',
        'clacoto.clacoto.clacoto_report:clacoto_report_recipe_save',
        'clacoto.clacoto.clacoto_report:clacoto_report_refresh',
        'clacoto.clacoto.clacoto_report:clacoto_report_schema_version',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections_collect',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections_contract',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections_group_default',
        'clacoto.clacoto.clacoto_report:clacoto_report_sections_order_default',
        'clacoto.clacoto.clacoto_report:clacoto_report_summary',
        'clacoto.clacoto.clacoto_report:clacoto_report_usage_apply',
        'clacoto.clacoto.clacoto_stats_renderer:CLACOTO_STATS_RENDERER_CONTRACT',
        'clacoto.clacoto.clacoto_stats_renderer:CLACOTO_STATS_RENDERER_GROUP',
        'clacoto.clacoto.clacoto_stats_renderer:clacoto_stats_renderer',
        'clacoto.clacoto.clacoto_stats_renderer:clacoto_stats_renderer_legacy',
        'clacoto.clacoto.clacoto_stats_renderer:clacoto_stats_renderer_page',
    ),
    4: (
        'clacoto.tool_.tool_find_bench:tool_find_bench_row_checks',
        'clacoto.tool_.tool_find_bench:tool_find_bench_row_good',
        'clacoto.tool_.tool_find_project:ToolFindProject',
    ),
    5: (
        'clacoto.clacoto.clacoto_stats_cache:clacoto_report_dir',
    ),
    6: (
        'clacoto.claude_.session.claude_subscription:claude_subscription_same',
    ),
    7: (
        'clacoto_tools.code_.code_dotted:code_dotted_name',
    ),
    9: (
        'clacoto.project.project_layer_template:project_layer_template_drift',
        'clacoto.project.project_layer_template:project_layer_template_main',
        'clacoto.project.project_layer_template:project_layer_template_render',
    ),
    10: (
        'clacoto.clacoto.clacoto_hook:clacoto_hook_main',
        'clacoto.clacoto.clacoto_report:clacoto_report_chain_plain',
        'clacoto.clacoto.clacoto_report:clacoto_report_step_parts',
        'clacoto.commit_.commit_pr:commit_pr_gh',
        'clacoto.commit_.commit_pr:commit_pr_retry',
    ),
    11: (
        'clacoto.clacoto.clacoto_alias:CLACOTO_ALIAS_KINDS',
        'clacoto.clacoto.clacoto_alias:DeprecatedAlias',
    ),
    12: (
        'clacoto.clacoto.clacoto_report:clacoto_report_slots_set',
    ),
    13: (
        'clacoto.clacoto.clacoto_settings:clacoto_settings_set',
        'clacoto.clacoto.clacoto_settings:clacoto_settings_state',
    ),
    14: (
        'clacoto.clacoto.clacoto_retro:CLACOTO_RETRO_ASK',
        'clacoto.clacoto.clacoto_retro:CLACOTO_RETRO_KEYS',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_extract',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_hash',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_instruction',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_normalize',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_out_instruction',
        'clacoto.clacoto.clacoto_retro:clacoto_retro_parse',
    ),
    15: (
        'clacoto.clacoto.clacoto_report:clacoto_report_reports_dir',
        'clacoto.docs_.docs_about:docs_about_html',
        'clacoto.docs_.docs_about:docs_about_packaged',
    ),
    16: (
        'clacoto.hook_.claude_hook.claude_hook:claude_hook_claude_pid',
        'clacoto.hook_.claude_hook.claude_hook:claude_hook_cli',
        'clacoto.hook_.claude_hook.claude_hook:claude_hook_is_tool',
        'clacoto.hook_.claude_hook.claude_hook:claude_hook_journal_path',
        'clacoto.hook_.claude_hook.claude_hook:claude_hook_tool_calls',
        'clacoto.hook_.claude_hook.claude_hook:claude_hook_transcript_rows',
        'clacoto.hook_.claude_hook.claude_hook:claude_hook_wanted',
        'clacoto.hook_.claude_hook.claude_hook_argv:CLAUDE_HOOK_ARGV_ASSIGN_RE',
        'clacoto.hook_.claude_hook.claude_hook_argv:CLAUDE_HOOK_ARGV_LAUNCHERS',
        'clacoto.hook_.claude_hook.claude_hook_argv:CLAUDE_HOOK_ARGV_SHELLS',
        'clacoto.hook_.claude_hook.claude_hook_argv:claude_hook_argv_c_texts',
        'clacoto.hook_.claude_hook.claude_hook_argv:claude_hook_argv_is_interpreter',
        'clacoto.hook_.claude_hook.claude_hook_argv:claude_hook_argv_split',
        'clacoto.hook_.claude_hook.claude_hook_argv:claude_hook_argv_words',
        'clacoto.hook_.claude_hook.gate.claude_hook_gate:claude_hook_gate_asked',
        'clacoto.hook_.claude_hook.gate.claude_hook_gate:claude_hook_gate_forget',
        'clacoto.hook_.claude_hook.gate.claude_hook_gate:claude_hook_gate_note',
        'clacoto.hook_.claude_hook.gate.claude_hook_gate:claude_hook_gate_noted',
        'clacoto.hook_.claude_hook.gate.claude_hook_gate:claude_hook_gate_off',
        'clacoto.hook_.claude_hook.gate.claude_hook_gate:claude_hook_gate_remember',
        'clacoto.hook_.claude_hook.gate.claude_hook_gate:claude_hook_gate_spot',
        'claude_plugin.claude_plugin_hooks:CLAUDE_PLUGIN_HOOKS_COMMAND',
        'claude_plugin.claude_plugin_hooks:claude_plugin_hooks_build_from',
        'claude_plugin.claude_plugin_hooks:claude_plugin_hooks_text_from',
        'claude_plugin.claude_plugin_hooks:claude_plugin_hooks_write_from',
    ),
    17: (
        'clacoto.tool_.tool_retro_signal:tool_retro_signal_records',
    ),
    19: (
        'clacoto.clacoto.clacoto_report:clacoto_report_live_example',
        'clacoto.clacoto.clacoto_report:clacoto_report_result_cases',
    ),
    20: (
        'clacoto.project.project:project_exec',
        'clacoto_tools.file_.file_walk:file_walk_defaults',
        'clacoto_tools.file_.file_write_atomic:file_write_atomic',
        'clacoto_tools.http_.http_guard:http_guard_allow',
        'clacoto_tools.http_.http_guard:http_guard_token',
        'clacoto_tools.image_.image_font_pick:image_font_pick_defaults',
        'clacoto_tools.path:clacoto_path_bootstrap',
        'clacoto_tools.path:clacoto_path_expand',
        'clacoto_tools.systemd_.systemd_service:systemd_service_install',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_allow_patterns',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_api_mismatch_speaks_one_line',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_card_says_what_the_wiring_says',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_fake_systemctl',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_floors_point_at_the_repository',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_hook_context',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_never_raises_without_base',
        'clacoto_tools.tests_.tests_plugin_seams:tests_plugin_seams_no_base',
        'clacoto_tools.text_.text_short:text_short',
    ),
    21: (
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_stage',
        'clacoto.clacoto.clacoto_journal:clacoto_journal_append',
    ),
    22: (
        'clacoto.clacoto.clacoto_extensions:clacoto_plugin_registry_records',
    ),
    23: (
        'clacoto.clacoto.clacoto_journal:clacoto_journal_register',
    ),
    24: (
        'clacoto_tools.code_.code_dotted:code_dotted_name',
    ),
    25: (
        'clacoto.hook_.hook_contract:hook_contract_check',
        'clacoto.hook_.hook_record:HOOK_RECORD_EXTENSION_GROUP',
        'clacoto.hook_.hook_record:HookRecord',
        'clacoto.hook_.hook_record:hook_record_discover',
    ),
    26: (
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_shown',
    ),
    27: (
        'clacoto.widget_.widget:Bar',
        'clacoto.widget_.widget:Break',
        'clacoto.widget_.widget:Command',
        'clacoto.widget_.widget:Gap',
        'clacoto.widget_.widget:Note',
        'clacoto.widget_.widget:Span',
        'clacoto.widget_.widget:Text',
        'clacoto.widget_.widget:Title',
        'clacoto.widget_.widget:Topic',
        'clacoto.widget_.widget:Widget',
        'clacoto.widget_.widget_plain:widget_plain',
        'clacoto.widget_.widget_terminal:widget_terminal',
    ),
    28: (
        'clacoto.clacoto.clacoto_hook_widgets:clacoto_hook_widgets_failure_format',
        'clacoto.widget_.widget_proof:widget_proof',
    ),
    29: (
        'clacoto.hook_.claude_hook.gate.claude_hook_gate_answer:claude_hook_gate_answer',
        'clacoto.hook_.claude_hook.gate.claude_hook_gate_answer:claude_hook_gate_answer_failure_widget',
        'clacoto.widget_.widget_message:widget_message',
    ),
}


# ── more repository rules ──

def _lint_rule_core_pins_agree(context):
    """No add-on falls behind: it pins the newest core commit that any other add-on pins, or a newer one.

    One add-on is released at a time, so the first of a set may go ahead and the others catch up at their
    own release. An installed copy of the repository itself is its past, not another add-on.
    """
    root = context['repo']
    own = _lint_core_pin(root)
    if not own:
        return []
    core = _lint_core_checkout(root)
    behind = {}
    for candidate in deploy_dependent_roots():
        rev = _lint_core_pin(candidate)
        if not rev or rev == own or _lint_project_name(candidate) == _lint_project_name(root):
            continue
        if not core or git_command_run(core, 'merge-base', '--is-ancestor', rev, own)[0] != 0:
            behind[_lint_project_name(candidate)] = rev
    return [_lint_finding(
        str(Path(root) / 'pyproject.toml'),
        f'pins clacoto at {own}, while the add-on {name} pins {rev}, which is not older',
        f'pin clacoto at {rev} or newer and regenerate the lock')
        for name, rev in sorted(behind.items())]


def _lint_project_name(root):
    """The name an add-on gives itself, the name of its folder without one."""
    data = _lint_pyproject(root, 'pyproject.toml')
    name = (data.get('project') or {}).get('name') if isinstance(data, dict) else ''
    return deploy_integrate_shared_normalize_name(name or Path(root).name)


def _lint_core_checkout(root):
    """The checkout of the core beside the main checkout of `root`; None when there is none."""
    try:
        beside = config_root_main_root(Path(root)).parent
    except (RuntimeError, OSError):
        return None
    return next((one for one in sorted(beside.glob('*'))
                 if (one / 'src' / 'clacoto' / 'clacoto').is_dir() and (one / '.git').exists()), None)


def _lint_rule_declared_version_has_tag(context):
    """Every declared version has its git tag, on the package's own tag pattern."""
    root = context['repo']
    tags = sorted(ref[len('refs/tags/'):] for ref in git_ref_snapshot(root)
                  if ref.startswith('refs/tags/'))
    if not tags:
        return []
    found = []
    for _package, name, current, pattern in _lint_packages(root):
        if not current:
            continue
        for tag in tags:
            match = re.fullmatch(pattern, tag)
            if match and _lint_versions_equal(match.group(1), current):
                break
        else:
            found.append(_lint_finding(
                'pyproject.toml',
                f'package {name!r} declares version {current} with no tag {pattern} '
                'for it in this repository',
                f'tag version {current} on the landed commit'))
    return found


def _lint_rule_script_names_unique(context):
    """No console script name is declared by two packages of the repository."""
    root = context['repo']
    declared = {}
    found = []
    for relative in ('pyproject.toml', 'clacoto-tools/pyproject.toml'):
        data = _lint_pyproject(root, relative)
        project = data.get('project') if isinstance(data, dict) else None
        scripts = project.get('scripts') if isinstance(project, dict) else None
        if not isinstance(scripts, dict):
            continue
        for name in sorted(scripts):
            if name in declared:
                found.append(_lint_finding(
                    relative,
                    f'console script {name!r} is declared again (first in {declared[name]})',
                    'give each console script one owner package'))
            else:
                declared[name] = relative
    return found


def _lint_rule_entry_points_exist(context):
    """Every entry point leads to an existing module and a name it defines."""
    root = context['repo']
    found = []
    for relative in ('pyproject.toml', 'clacoto-tools/pyproject.toml'):
        data = _lint_pyproject(root, relative)
        project = data.get('project') if isinstance(data, dict) else None
        groups = project.get('entry-points') if isinstance(project, dict) else None
        if not isinstance(groups, dict):
            continue
        base = root / 'clacoto-tools' if relative.startswith('clacoto-tools/') else root
        for group, entries in sorted(groups.items()):
            if not isinstance(entries, dict):
                continue
            for name, value in sorted(entries.items()):
                module, _, attr = str(value).partition(':')
                if not module or (':' in str(value) and not attr):
                    found.append(_lint_finding(
                        relative,
                        f'entry point {name!r} in group {group!r} is {value!r}, '
                        'not `module` or `module:name`',
                        'write the entry point as `module` or `module:name`'))
                    continue
                path = _lint_module_file(base, module)
                if path is None:
                    found.append(_lint_finding(
                        relative,
                        f'entry point {name!r} in group {group!r} leads to module '
                        f'{module!r}, which has no file',
                        f'create the module, or point the entry point at an existing one'))
                    continue
                # A bare module is a valid entry point: pytest plugins are declared so.
                if attr and not _lint_attr_defined(path, attr):
                    found.append(_lint_finding(
                        _lint_relative(root, path),
                        f'entry point {name!r} in group {group!r} leads to {module}:{attr}, '
                        'but the module defines no such name',
                        f'define {attr} in {module}, or point the entry point at an existing name'))
    return found


def _lint_rule_top_modules_unique(context):
    """No top module lives in two of our packages (`src/` and the tools member)."""
    root = context['repo']
    owners = {}
    found = []
    for base, label in ((root / 'src', 'src'), (root / 'clacoto-tools', 'clacoto-tools')):
        try:
            children = sorted(base.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_dir() and (child / '__init__.py').is_file():
                name = child.name
            elif child.suffix == '.py':
                name = child.stem
            else:
                continue
            if name in owners and owners[name] != label:
                found.append(_lint_finding(
                    str(child),
                    f'top module {name!r} lives in {owners[name]} and in {label}',
                    'keep each top module in one package; the other imports it'))
            else:
                owners.setdefault(name, label)
    return found


def _lint_rule_release_tree_clean(context):
    """Nothing uncommitted and nothing unpushed when a release is cut."""
    root = context['repo']
    try:
        dirty = git_command_ask(root, 'status', '--porcelain')
    except Exception:                                # noqa: BLE001 — not a git repo: silent
        return []
    if not dirty:
        dirty = ''
    found = []
    if dirty:
        lines = [one for one in dirty.splitlines() if one.strip()]
        found.append(_lint_finding(
            str(root), f'{len(lines)} file(s) are uncommitted: {lines[0]}',
            'commit the working tree before releasing'))
    try:
        default = git_ref_default_branch(root)
    except Exception:                                # noqa: BLE001 — no default branch to compare
        default = ''
    if default:
        try:
            head = git_command_ask(root, 'rev-parse', 'HEAD')
            upstream = git_command_ask(root, 'rev-parse', f'origin/{default}')
        except Exception:                            # noqa: BLE001 — no upstream: nothing to compare
            head, upstream = '', ''
        if head and upstream and not git_ref_is_ancestor(root, head, upstream):
            found.append(_lint_finding(
                str(root),
                f'HEAD {head[:12]} has commits not pushed: origin/{default} is at '
                f'{upstream[:12]}',
                f'push the default branch before releasing'))
    return found


def _lint_rule_min_api_level_agrees(context):
    """`min_api_level` is one number in `plugin.json` and in the registration, and covers
    every frozen core name the extension imports."""
    root = context['repo']
    manifest = root / '.claude-plugin' / 'plugin.json'
    try:
        data = json.loads(manifest.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    block = data.get('clacoto') if isinstance(data, dict) else None
    declared = block.get('min_api_level') if isinstance(block, dict) else None
    pyproject = _lint_pyproject(root, 'pyproject.toml')
    project = pyproject.get('project') if isinstance(pyproject, dict) else None
    groups = project.get('entry-points') if isinstance(project, dict) else None
    entries = groups.get('clacoto.extensions') if isinstance(groups, dict) else None
    if not entries or not isinstance(entries, dict) or not entries:
        return []
    found = []
    registered = None
    for name, value in sorted(entries.items()):
        module, _, attr = str(value).partition(':')
        path = _lint_module_file(root, module) if module and attr else None
        registered = _lint_registration_level(path, attr) if path else None
        if registered is None:
            found.append(_lint_finding(
                'pyproject.toml',
                f'extension entry point {name!r} leads to {value!r} with no readable '
                'min_api_level in the registration',
                'declare min_api_level in the registration dict'))
        break
    if declared is not None and registered is not None and declared != registered:
        found.append(_lint_finding(
            '.claude-plugin/plugin.json',
            f'min_api_level {declared} in plugin.json differs from {registered} in the '
            'registration',
            'declare one min_api_level in both places'))
    level = declared if isinstance(declared, int) else registered
    if isinstance(level, int):
        for address, frozen_level in sorted(
                _lint_imported_frozen_names(root).items()):
            if frozen_level > level:
                found.append(_lint_finding(
                    'pyproject.toml',
                    f'min_api_level {level} does not cover the frozen name {address}, '
                    f'frozen at API level {frozen_level}',
                    f'raise min_api_level to {frozen_level}'))
    return found


def _lint_rule_rule_holders_exist(context):
    """Every rule page row has an id and an existing holder; no deploy_lint rule is unnamed."""
    root = context['repo']
    pages = [root / relative for relative in DEPLOY_LINT_RULE_PAGES
             if (root / relative).is_file()]
    if not any(relative in ('docs/rule/deploy.md', 'docs/rule/deploy_env.md')
               for relative in DEPLOY_LINT_RULE_PAGES
               if (root / relative).is_file()):
        return []
    from clacoto.deploy_.deploy_lint import _DEPLOY_LINT_RULES
    lint_rules = {name for name, *_ in _DEPLOY_LINT_RULES}
    found = []
    seen = {}
    named_lint = set()
    tables = 0
    for path in pages:
        relative = path.relative_to(root).as_posix()
        rows, table_count = _lint_rule_table_rows(path)
        tables += table_count
        if not table_count:
            found.append(_lint_finding(
                relative, 'the rule page has no id/rule/holder table',
                'give every rule a row with id, rule and holder'))
            continue
        for line_no, cells in rows:
            if len(cells) != 3:
                found.append(_lint_finding(
                    f'{relative}:{line_no}',
                    f'rule row has {len(cells)} cells, expected id, rule and holder',
                    'write one rule id, its rule and one holder in the row'))
                continue
            rule_id, rule_text, holder = cells
            if not rule_id:
                found.append(_lint_finding(
                    f'{relative}:{line_no}', 'rule row has no id',
                    'give the rule a short stable id'))
                continue
            if not rule_text:
                found.append(_lint_finding(
                    f'{relative}:{line_no}', f"rule {rule_id!r} has no rule text",
                    'state the rule this id names'))
            if not holder:
                found.append(_lint_finding(
                    f'{relative}:{line_no}', f"rule {rule_id!r} has no holder",
                    'name the check or write by hand: <reason>'))
                continue
            if rule_id in seen:
                first = seen[rule_id]
                found.append(_lint_finding(
                    f'{relative}:{line_no}',
                    f'rule id {rule_id!r} is already used at {first}',
                    'give each rule one id and one holder'))
            else:
                seen[rule_id] = f'{relative}:{line_no}'
            error, lint_name = _lint_rule_holder_error(root, holder, lint_rules)
            if error:
                found.append(_lint_finding(
                    f'{relative}:{line_no}',
                    f"rule {rule_id!r} has holder {holder!r}: {error}",
                    'name an existing deploy_lint rule, deploy_ship step, test path::name, '
                    'or by hand: <reason>'))
            if lint_name:
                named_lint.add(lint_name)
    if tables:
        for name in sorted(lint_rules - named_lint):
            found.append(_lint_finding(
                'docs/rule/deploy.md',
                f'deploy_lint rule {name!r} is named by no rule holder',
                f'add a rule row whose holder names deploy_lint:{name}'))
    return found


def _lint_rule_table_rows(path):
    """`(line number, cells)` for every row of an id/rule/holder table; fences are skipped."""
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return [], 0
    rows = []
    tables = 0
    in_fence = False
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith('```'):
            in_fence = not in_fence
            index += 1
            continue
        if in_fence or not stripped.startswith('|'):
            index += 1
            continue
        header = _lint_table_cells(stripped)
        if tuple(header) != ('id', 'rule', 'holder'):
            index += 1
            continue
        tables += 1
        index += 1
        while index < len(lines) and lines[index].strip().startswith('|'):
            cells = _lint_table_cells(lines[index].strip())
            if cells and all(re.fullmatch(r':?-{3,}:?', cell) for cell in cells if cell):
                index += 1
                continue
            rows.append((index + 1, cells))
            index += 1
    return rows, tables


def _lint_table_cells(line):
    parts = line.strip().strip('|').split('|')
    return [part.strip().strip('`').strip() for part in parts]


def _lint_rule_holder_error(root, holder, lint_rules):
    """The error and the named lint rule (or empty) for one holder cell."""
    text = str(holder or '').strip()
    if text.startswith('by hand:'):
        reason = text[len('by hand:'):].strip()
        return ('' if reason else 'by hand has no reason'), ''
    for prefix, kind in (('deploy_lint:', 'lint'), ('lint:', 'lint'),
                         ('deploy_ship:', 'step'), ('step:', 'step'),
                         ('test:', 'test')):
        if not text.startswith(prefix):
            continue
        name = text[len(prefix):].strip()
        if kind == 'lint':
            if name not in lint_rules:
                return f'{name!r} is not a deploy_lint rule', ''
            return '', name
        if kind == 'step':
            if name not in DEPLOY_LINT_SHIP_STEPS:
                return f'{name!r} is not a deploy_ship step', ''
            return '', ''
        text = name
        break
    if '::' in text:
        relative, _, name = text.partition('::')
        path = root / relative
        if not relative or not path.is_file():
            return f'test file {relative!r} does not exist', ''
        if not name:
            return 'test holder has no test name', ''
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        except (OSError, SyntaxError) as bad:
            return f'test file {relative!r} cannot be read: {bad}', ''
        if not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and node.name == name for node in tree.body):
            return f'{relative} has no top-level test {name!r}', ''
        return '', ''
    if text in lint_rules:
        return '', text
    if text in DEPLOY_LINT_SHIP_STEPS:
        return '', ''
    return 'not a deploy_lint rule, deploy_ship step, test path::name or by hand reason', ''


def _lint_pyproject(root, relative):
    try:
        data = tomllib.loads((Path(root) / relative).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _lint_core_pin(root):
    """The commit this repository pins `clacoto` at, from its sources, export or lock."""
    data = _lint_pyproject(root, 'pyproject.toml')
    sources = ((data.get('tool') or {}).get('uv') or {}).get('sources') \
        if isinstance(data, dict) else None
    if isinstance(sources, dict):
        for key, raw in sources.items():
            if deploy_integrate_shared_normalize_name(key) != 'clacoto':
                continue
            for one in raw if isinstance(raw, list) else [raw]:
                if isinstance(one, dict) and one.get('rev'):
                    return str(one['rev'])
    for path in (Path(root) / 'requirements-pinned.txt', Path(root) / 'uv.lock'):
        try:
            lines = path.read_text(encoding='utf-8').splitlines()
        except OSError:
            continue
        for line in lines:
            match = re.match(r'(?i)^clacoto(?:\[[^\]]*\])?\s*@\s*git\+[^\s@]+@([0-9a-fA-F]{40})',
                             line.strip())
            if match:
                return match.group(1)
    return ''


def _lint_module_candidates(base, module):
    """Candidate module paths from the defaults, package-dir and packages.find.where."""
    base = Path(base)
    parts = [one for one in str(module or '').split('.') if one]
    if not parts:
        return []
    roots = [base / 'src', base]
    data = _lint_pyproject(base, 'pyproject.toml')
    tool = data.get('tool') if isinstance(data.get('tool'), dict) else {}
    setuptools = tool.get('setuptools') if isinstance(tool.get('setuptools'), dict) else {}
    candidates = []
    package_dir = setuptools.get('package-dir')
    if isinstance(package_dir, dict):
        for key, value in package_dir.items():
            if not isinstance(value, str) or not value:
                continue
            key_text = str(key or '').strip('.')
            key_parts = key_text.split('.') if key_text else []
            if key_parts and parts[:len(key_parts)] != key_parts:
                continue
            rest = parts[len(key_parts):]
            if rest:
                candidates.append(base / value / Path(*rest))
            elif key_parts:
                candidates.append(base / value)
    packages = setuptools.get('packages')
    find = packages.get('find') if isinstance(packages, dict) else None
    where = find.get('where') if isinstance(find, dict) else None
    if isinstance(where, str):
        where = [where]
    for one in where or []:
        if isinstance(one, str) and one:
            roots.append(base / one)
    for root in roots:
        candidates.append(root.joinpath(*parts))
    return candidates


def _lint_module_file(base, module):
    """The file a dotted module name lives at under the declared package roots, or None."""
    for candidate in _lint_module_candidates(base, module):
        module_file = candidate.with_suffix('.py')
        if module_file.is_file():
            return module_file
        package_file = candidate / '__init__.py'
        if package_file.is_file():
            return package_file
    return None


def _lint_attr_defined(path, attr):
    """Whether the module file defines `attr` at top level (assign, def, class, import)."""
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError):
        return False
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and node.name == attr:
            return True
        if isinstance(node, ast.Assign):
            if any(isinstance(target, ast.Name) and target.id == attr
                   for target in node.targets):
                return True
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and node.target.id == attr:
            return True
        if isinstance(node, ast.Import):
            if any((alias.asname or alias.name.split('.')[0]) == attr for alias in node.names):
                return True
        if isinstance(node, ast.ImportFrom):
            if any(alias.asname or alias.name == attr for alias in node.names):
                return True
    return False


def _lint_registration_level(path, attr):
    """The `min_api_level` literal of the registration dict assigned to `attr`, or None."""
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == attr
                   for target in node.targets):
            continue
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, SyntaxError):
            return None
        if isinstance(value, dict) and isinstance(value.get('min_api_level'), int) \
                and not isinstance(value.get('min_api_level'), bool):
            return value['min_api_level']
        return None
    return None


def _lint_imported_frozen_names(root):
    """`module:name` -> API level of every frozen core name imported by non-test files."""
    levels = {}
    for level, names in _LINT_API_LEVELS.items():
        for name in names:
            levels[name] = level
    found = {}
    for path in sorted(file_walk(Path(root), suffixes=('.py',), prune=_lint_prune_source)):
        if path.name.endswith('_test.py') or path.name.startswith('test_'):
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            for alias in node.names:
                address = f'{node.module}:{alias.name}'
                if address in levels:
                    found[address] = levels[address]
    return found
