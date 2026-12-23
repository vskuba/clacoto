"""The plugin manifest name equals the pyproject [project] name.

Search: plugin_name validator, check plugin_name, plugin_name helper
"""
from ..helpers.plugin_manifest import plugin_manifest
from ..helpers.plugin_project import plugin_project

BAD = {
    '.claude-plugin/plugin.json': (
        '{\n'
        '  "name": "other-plugin",\n'
        '  "version": "0.1.0",\n'
        '  "description": "Sample plugin",\n'
        '  "author": {"name": "Sample"},\n'
        '  "repository": "https://example.invalid/sample",\n'
        '  "keywords": ["sample"],\n'
        '  "dependencies": ["clacoto@clacoto"],\n'
        '  "clacoto": {"min_api_level": "1", "min_base_version": "1"}\n'
        '}\n'
    ),
    'other_plugin/__init__.py': '',
    'pyproject.toml': '[project]\nname = "sample-plugin"\nversion = "0.1.0"\n',
}


def plugin_name(file):
    """Report a manifest name that differs from pyproject [project] name.
    
    Search: plugin_name validator, check plugin_name, plugin_name helper
    """
    try:
        data = plugin_manifest(file)
    except ValueError as exc:
        return f'line 1: a valid plugin.json, found error: {exc}'
    try:
        project = plugin_project(file.open('pyproject.toml'))
    except (OSError, ValueError) as exc:
        return f'line 1: pyproject.toml [project] name, found error: {exc}'
    expected = project.get('name')
    if not isinstance(expected, str) or not expected:
        return 'line 1: pyproject.toml [project] name, found missing'
    found = data.get('name')
    if found != expected:
        return (f'line {_line(file, chr(34) + "name" + chr(34))}: plugin name {expected}, '
                f'found plugin name {found}')
    return True


def _line(file, needle):
    for number, line in enumerate(file.anywhere.splitlines(), 1):
        if needle in line:
            return number
    return 1
