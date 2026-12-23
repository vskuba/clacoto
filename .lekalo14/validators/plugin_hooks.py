"""Every skill folder holds SKILL.md and hook commands point to existing files.

Search: plugin_hooks validator, check plugin_hooks, plugin_hooks helper
"""
import json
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
    'sample_plugin/__init__.py': '',
    'pyproject.toml': '[project]\nname = "sample-plugin"\nversion = "0.1.0"\n',
    'skills/sample/README.md': '# Sample skill\n',
    'hooks/hooks.json': (
        '{"hooks": {"PreToolUse": [{"hooks": [{"type": "command", '
        '"command": "${CLAUDE_PLUGIN_ROOT}/hooks/missing.sh"}]}]}}\n'
    ),
}


def plugin_hooks(file):
    """Report skill folders without SKILL.md and hook references to missing files.
    
    Search: plugin_hooks validator, check plugin_hooks, plugin_hooks helper
    """
    try:
        plugin_manifest(file)
    except ValueError as exc:
        return f'line 1: a valid plugin.json, found error: {exc}'
    out = []
    skills = set()
    for rel in file.files('skills/**/*'):
        parts = rel.split('/')
        if len(parts) >= 3 and parts[0] == 'skills':
            skills.add(parts[1])
    present = set(file.files('skills/*/SKILL.md'))
    for folder in sorted(skills):
        if f'skills/{folder}/SKILL.md' not in present:
            out.append(f'line 1: skill file skills/{folder}/SKILL.md, '
                       f'found no SKILL.md in skills/{folder}')
    try:
        hooks = file.open('hooks/hooks.json')
    except (OSError, ValueError):
        hooks = None
    if hooks is not None:
        text = hooks.anywhere
        try:
            data = json.loads(text)
        except ValueError as exc:
            out.append(f'line 1: a valid hooks/hooks.json, found error: {exc}')
        else:
            for command in _commands(data):
                for ref in re.findall(r'\$\{CLAUDE_PLUGIN_ROOT\}/([^\s"\'`]+)', command):
                    if not file.files(ref):
                        out.append(f'line {_line(text, ref)}: file {ref} exists, '
                                   f'found missing {ref}')
    return '\n'.join(out) if out else True


def _commands(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == 'command' and isinstance(item, str):
                yield item
            else:
                yield from _commands(item)
    elif isinstance(value, list):
        for item in value:
            yield from _commands(item)


def _line(text, needle):
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    return 1
