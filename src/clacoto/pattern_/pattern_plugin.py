"""The plugin pattern: a repository with a Claude Code plugin manifest.

Search: check plugin manifest, plugin package folder, plugin name and version,
plugin skills and hooks layout, plugin base dependency, plugin required fields.

Documentation: pattern_lint

The kind is the repository whose root carries `.claude-plugin/plugin.json`. The manifest file is
the file that matches the kind; the rules read the manifest and the repository around it.
"""
from __future__ import annotations

import re
from pathlib import Path

_PATTERN_PLUGIN_REQUIRED_FIELDS = (
    'name', 'version', 'description', 'author', 'repository', 'keywords')


def pattern_plugin_match(path) -> bool:
    """True when the file is the plugin manifest of a repository.

    Search: is this a plugin, find plugin manifest, match plugin kind.
    """
    spot = Path(path)
    return spot.name == 'plugin.json' and spot.parent.name == '.claude-plugin'


def pattern_plugin_package_folder(path) -> list:
    """The plugin has a snake_case package folder with `__init__.py` in the repository root.

    Search: plugin package folder, snake_case plugin package, root package folder.
    """
    root, data, error = _pattern_plugin_manifest(path)
    if error:
        return [_pattern_plugin_finding(1, 'a valid plugin.json', f'error: {error}')]
    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        return [_pattern_plugin_finding(1, 'plugin name', 'missing')]
    folder = _pattern_plugin_snake_case(name)
    spot = root / folder
    if not spot.is_dir():
        return [_pattern_plugin_finding(
            1, f'folder {folder}/__init__.py', f'no folder {folder}')]
    if not (spot / '__init__.py').is_file():
        return [_pattern_plugin_finding(
            1, f'file {folder}/__init__.py', f'no __init__.py in {folder}')]
    return []


def pattern_plugin_name_pair(path) -> list:
    """The plugin manifest name equals the pyproject `[project] name`.

    Search: plugin name pair, manifest name matches pyproject, plugin project name.
    """
    root, data, error = _pattern_plugin_manifest(path)
    if error:
        return [_pattern_plugin_finding(1, 'a valid plugin.json', f'error: {error}')]
    project, error = _pattern_plugin_project(root)
    if error:
        return [_pattern_plugin_finding(
            1, 'pyproject.toml [project] name', f'error: {error}')]
    expected = project.get('name')
    if not isinstance(expected, str) or not expected:
        return [_pattern_plugin_finding(
            1, 'pyproject.toml [project] name', 'missing')]
    found = data.get('name')
    if found != expected:
        return [_pattern_plugin_finding(
            _pattern_plugin_line(path, '"name"'),
            f'plugin name {expected}', f'plugin name {found}')]
    return []


def pattern_plugin_version_pair(path) -> list:
    """The plugin manifest version equals the pyproject `[project] version`.

    Search: plugin version pair, manifest version matches pyproject, plugin project version.
    """
    root, data, error = _pattern_plugin_manifest(path)
    if error:
        return [_pattern_plugin_finding(1, 'a valid plugin.json', f'error: {error}')]
    project, error = _pattern_plugin_project(root)
    if error:
        return [_pattern_plugin_finding(
            1, 'pyproject.toml [project] version', f'error: {error}')]
    expected = project.get('version')
    if not isinstance(expected, str) or not expected:
        return [_pattern_plugin_finding(
            1, 'pyproject.toml [project] version', 'missing')]
    found = data.get('version')
    if found != expected:
        return [_pattern_plugin_finding(
            _pattern_plugin_line(path, '"version"'),
            f'plugin version {expected}', f'plugin version {found}')]
    return []


def pattern_plugin_layout(path) -> list:
    """Every skill folder holds `SKILL.md`; hook commands point to existing files.

    Search: plugin layout, skill SKILL.md location, hook command target exists.
    """
    root, _data, error = _pattern_plugin_manifest(path)
    if error:
        return [_pattern_plugin_finding(1, 'a valid plugin.json', f'error: {error}')]
    out = []
    skills = root / 'skills'
    if skills.is_dir():
        for folder in sorted(skills.iterdir()):
            if not folder.is_dir() or folder.name.startswith('.'):
                continue
            if not (folder / 'SKILL.md').is_file():
                out.append(_pattern_plugin_finding(
                    1, f'skill file skills/{folder.name}/SKILL.md',
                    f'no SKILL.md in skills/{folder.name}'))
    hooks = root / 'hooks' / 'hooks.json'
    if hooks.is_file():
        data, error = _pattern_plugin_json(hooks)
        if error:
            out.append(_pattern_plugin_finding(
                1, 'a valid hooks/hooks.json', f'error: {error}', hooks))
        else:
            for command in _pattern_plugin_commands(data):
                for ref in re.findall(r'\$\{CLAUDE_PLUGIN_ROOT\}/([^\s"\'`]+)', command):
                    if not (root / ref).is_file():
                        out.append(_pattern_plugin_finding(
                            _pattern_plugin_line(hooks, ref),
                            f'file {ref} exists', f'missing {ref}', hooks))
    return out


def pattern_plugin_base(path) -> list:
    """An add-on names the base in dependencies and carries both base bounds; the base does not.

    Search: plugin base dependency, clacoto min api level, clacoto min base version.
    """
    _root, data, error = _pattern_plugin_manifest(path)
    if error:
        return [_pattern_plugin_finding(1, 'a valid plugin.json', f'error: {error}')]
    name = data.get('name')
    dependencies = data.get('dependencies')
    if name == 'clacoto':
        wrong = []
        if isinstance(dependencies, list) and 'clacoto@clacoto' in dependencies:
            wrong.append('dependencies names clacoto@clacoto')
        if 'clacoto' in data:
            wrong.append('clacoto block present')
        if wrong:
            return [_pattern_plugin_finding(
                _pattern_plugin_line(path, '"dependencies"'),
                'base plugin without a clacoto dependency and without a clacoto block',
                ', '.join(wrong))]
        return []
    missing = []
    if not isinstance(dependencies, list) or 'clacoto@clacoto' not in dependencies:
        missing.append('dependencies clacoto@clacoto')
    block = data.get('clacoto')
    if not isinstance(block, dict):
        missing.append('clacoto block')
    else:
        for key in ('min_api_level', 'min_base_version'):
            if key not in block or block[key] in (None, ''):
                missing.append(f'clacoto.{key}')
    if missing:
        return [_pattern_plugin_finding(
            _pattern_plugin_line(path, '"dependencies"'),
            'dependencies clacoto@clacoto and clacoto.min_api_level + clacoto.min_base_version',
            'missing: ' + ', '.join(missing))]
    return []


def pattern_plugin_fields(path) -> list:
    """The manifest carries the official required name and the fields all our plugins share.

    Search: plugin manifest fields, required plugin fields, plugin keywords and repository.
    """
    _root, data, error = _pattern_plugin_manifest(path)
    if error:
        return [_pattern_plugin_finding(1, 'a valid plugin.json', f'error: {error}')]
    missing = [name for name in _PATTERN_PLUGIN_REQUIRED_FIELDS
               if name not in data or _pattern_plugin_empty(data.get(name))]
    if missing:
        return [_pattern_plugin_finding(
            1, 'fields: ' + ', '.join(_PATTERN_PLUGIN_REQUIRED_FIELDS),
            'missing: ' + ', '.join(missing))]
    return []


PATTERN = {
    'entity': 'plugin',
    'page': 'pattern_plugin',
    'match': pattern_plugin_match,
    'rules': {
        'plugin_package_folder': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_plugin_package_folder},
        'plugin_name_pair': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_plugin_name_pair},
        'plugin_version_pair': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_plugin_version_pair},
        'plugin_layout': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_plugin_layout},
        'plugin_base': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_plugin_base},
        'plugin_fields': {
            'level': 'stop', 'checked': 'lint', 'run': pattern_plugin_fields},
    },
}


def _pattern_plugin_manifest(path) -> tuple:
    from clacoto.pattern_.pattern_lint import _pattern_lint_json
    spot = Path(path)
    root = spot.parent.parent
    data, error = _pattern_lint_json(spot)
    return root, data if isinstance(data, dict) else {}, error


def _pattern_plugin_project(root) -> tuple:
    from clacoto.pattern_.pattern_lint import _pattern_lint_toml
    data, error = _pattern_lint_toml(Path(root) / 'pyproject.toml')
    if error:
        return {}, error
    project = data.get('project') if isinstance(data, dict) else None
    return (project if isinstance(project, dict) else {}), ''


def _pattern_plugin_json(path) -> tuple:
    from clacoto.pattern_.pattern_lint import _pattern_lint_json
    data, error = _pattern_lint_json(path)
    return data if isinstance(data, dict) else {}, error


def _pattern_plugin_line(path, needle) -> int:
    from clacoto.pattern_.pattern_lint import _pattern_lint_line_of
    return _pattern_lint_line_of(path, needle)


def _pattern_plugin_finding(line, expected, found, file=None) -> dict:
    from clacoto.pattern_.pattern_lint import _pattern_lint_finding
    row = _pattern_lint_finding(line, expected, found)
    if file is not None:
        row['file'] = file
    return row


def _pattern_plugin_snake_case(name: str) -> str:
    return re.sub(r'[^a-z0-9]+', '_', str(name).lower()).strip('_')


def _pattern_plugin_empty(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return not value
    return False


def _pattern_plugin_commands(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == 'command' and isinstance(item, str):
                yield item
            else:
                yield from _pattern_plugin_commands(item)
    elif isinstance(value, list):
        for item in value:
            yield from _pattern_plugin_commands(item)
