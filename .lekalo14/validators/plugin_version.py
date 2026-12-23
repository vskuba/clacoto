"""The plugin manifest version equals the pyproject [project] version.

Search: plugin_version validator, check plugin_version, plugin_version helper
"""
from ..helpers.plugin_manifest import plugin_manifest
from ..helpers.plugin_project import plugin_project

BAD = {
    '.claude-plugin/plugin.json': (
        '{\n'
        '  "name": "sample-plugin",\n'
        '  "version": "0.2.0",\n'
        '  "description": "Sample plugin",\n'
        '  "author": {"name": "Sample"},\n'
        '  "repository": "https://example.invalid/sample",\n'
        '  "keywords": ["sample"],\n'
        '  "dependencies": ["clacoto@clacoto"],\n'
        '  "clacoto": {"min_api_level": "1", "min_base_version": "1"}\n'
        '}\n'
    ),
    'sample_plugin/__init__.py': '',
    'pyproject.toml': '[project]\nname = "sample-plugin"\nversion = "0.1.0"\n',
}


def plugin_version(file):
    """Report a manifest version that differs from pyproject [project] version.
    
    Search: plugin_version validator, check plugin_version, plugin_version helper
    """
    try:
        data = plugin_manifest(file)
    except ValueError as exc:
        return f'line 1: a valid plugin.json, found error: {exc}'
    try:
        project = plugin_project(file.open('pyproject.toml'))
    except (OSError, ValueError) as exc:
        return f'line 1: pyproject.toml [project] version, found error: {exc}'
    expected = project.get('version')
    if not isinstance(expected, str) or not expected:
        return 'line 1: pyproject.toml [project] version, found missing'
    found = data.get('version')
    if found != expected:
        return (f'line {_line(file, chr(34) + "version" + chr(34))}: '
                f'plugin version {expected}, found plugin version {found}')
    return True


def _line(file, needle):
    for number, line in enumerate(file.anywhere.splitlines(), 1):
        if needle in line:
            return number
    return 1
