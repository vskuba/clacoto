"""Floor, lock and git pin readings shared by the pin rules.

Search: release lint floors, locked package versions, git pin records, core pin.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_meta import deploy_meta_normalize_name
from clacoto_tools.config_.config_root import config_root_main_root
from pathlib import Path
import re
import tomllib
from clacoto.release_rule_.release_rule_base import _lint_finding, _lint_pyproject, _lint_relative, _lint_version_key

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
            found.setdefault(deploy_meta_normalize_name(match.group(1)), []).append(
                (match.group(2), relative, relative))
    return found

def _lint_locked_package_versions(root):
    found = {}
    targets = ('clacoto', 'clacoto-tools')

    def add(name, value):
        name = deploy_meta_normalize_name(name)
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
                        'name': deploy_meta_normalize_name(name), 'rev': str(row.get('rev') or ''),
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
                'name': deploy_meta_normalize_name(one.get('name')),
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
            found.add(deploy_meta_normalize_name(match.group(1)))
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
    return {'name': deploy_meta_normalize_name(name), 'rev': rev}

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

def _lint_project_name(root):
    """The name an add-on gives itself, the name of its folder without one."""
    data = _lint_pyproject(root, 'pyproject.toml')
    name = (data.get('project') or {}).get('name') if isinstance(data, dict) else ''
    return deploy_meta_normalize_name(name or Path(root).name)

def _lint_core_checkout(root):
    """The checkout of the core beside the main checkout of `root`; None when there is none."""
    try:
        beside = config_root_main_root(Path(root)).parent
    except (RuntimeError, OSError):
        return None
    return next((one for one in sorted(beside.glob('*'))
                 if (one / 'src' / 'clacoto' / 'clacoto').is_dir() and (one / '.git').exists()), None)

def _lint_core_pin(root):
    """The commit this repository pins `clacoto` at, from its sources, export or lock."""
    data = _lint_pyproject(root, 'pyproject.toml')
    sources = ((data.get('tool') or {}).get('uv') or {}).get('sources') \
        if isinstance(data, dict) else None
    if isinstance(sources, dict):
        for key, raw in sources.items():
            if deploy_meta_normalize_name(key) != 'clacoto':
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
