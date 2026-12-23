"""The plugin has a snake_case package folder with __init__.py in the project root.

Search: plugin_folder validator, check plugin_folder, plugin_folder helper
"""
import re

from ..helpers.plugin_manifest import plugin_manifest

BAD = {
    '.claude-plugin/plugin.json': (
        '{\n'
        '  "name": "sample-plugin",\n'
        '  "version": "0.1.0",\n'
        '  "description": "Sample plugin",\n'
        '  "author": {"name": "Sample"},\n'
        '  "repository": "https://example.invalid/sample",\n'
        '  "keywords": ["sample"],\n'
        '  "dependencies": ["clacoto@clacoto"],\n'
        '  "clacoto": {"min_api_level": "1", "min_base_version": "1"}\n'
        '}\n'
    ),
    'src/sample_plugin/__init__.py': '',
    'pyproject.toml': '[project]\nname = "sample-plugin"\nversion = "0.1.0"\n',
}


def plugin_folder(file):
    """Report a missing snake_case package folder or its missing __init__.py.
    
    Search: plugin_folder validator, check plugin_folder, plugin_folder helper
    """
    try:
        data = plugin_manifest(file)
    except ValueError as exc:
        return f'line 1: a valid plugin.json, found error: {exc}'
    name = data.get('name')
    if not isinstance(name, str) or not name.strip():
        return 'line 1: plugin name, found missing'
    folder = re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')
    inside = file.files(f'{folder}/**/*')
    if not inside:
        return f'line 1: folder {folder}/__init__.py, found no folder {folder}'
    if f'{folder}/__init__.py' not in inside:
        return f'line 1: file {folder}/__init__.py, found no __init__.py in {folder}'
    return True
