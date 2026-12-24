"""An add-on names the base in dependencies and carries both base bounds.

Search: plugin_base validator, check plugin_base, plugin_base helper
"""
from ..helpers.plugin_manifest import plugin_manifest

BAD = {
    '.claude-plugin/plugin.json': (
        '{\n'
        '  "name": "sample-plugin",\n'
        '  "version": "0.1.0",\n'
        '  "description": "Sample plugin",\n'
        '  "author": {"name": "Sample"},\n'
        '  "repository": "https://example.invalid/sample",\n'
        '  "keywords": ["sample"]\n'
        '}\n'
    ),
    'sample_plugin/__init__.py': '',
    'pyproject.toml': '[project]\nname = "sample-plugin"\nversion = "0.1.0"\n',
}


def plugin_base(file):
    """Report a missing base dependency or missing base bounds on an add-on manifest.
    
    Search: plugin_base validator, check plugin_base, plugin_base helper
    """
    try:
        data = plugin_manifest(file)
    except ValueError as exc:
        return f'line 1: a valid plugin.json, found error: {exc}'
    name = data.get('name')
    dependencies = data.get('dependencies')
    if name == 'clacoto':
        wrong = []
        if isinstance(dependencies, list) and 'clacoto@clacoto' in dependencies:
            wrong.append('dependencies names clacoto@clacoto')
        if 'clacoto' in data:
            wrong.append('clacoto block present')
        if wrong:
            return (f'line {_line(file, chr(34) + "dependencies" + chr(34))}: '
                    'base plugin without a clacoto dependency and without a clacoto block, '
                    f'found {", ".join(wrong)}')
        return True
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
        return (f'line {_line(file, chr(34) + "dependencies" + chr(34))}: '
                'dependencies clacoto@clacoto and clacoto.min_api_level + '
                'clacoto.min_base_version, found missing: ' + ', '.join(missing))
    return True


def _line(file, needle):
    for number, line in enumerate(file.anywhere.splitlines(), 1):
        if needle in line:
            return number
    return 1
