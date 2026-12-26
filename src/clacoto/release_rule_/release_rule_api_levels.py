"""The min_api_level_agrees release rule: one specification, findings when it does not hold.

Search: min_api_level_agrees rule, deploy lint min_api_level_agrees, release rule min_api_level_agrees.
Documentation: deploy_lint
"""
import json
from clacoto.release_rule_.release_rule_api import _lint_imported_frozen_names
from clacoto.release_rule_.release_rule_base import _lint_finding, _lint_module_file, _lint_pyproject, _lint_registration_level

def release_rule_api_levels(context):
    """`min_api_level` is one number in `plugin.json` and in the registration, and covers
    Search: release_rule_api_levels release rule, deploy lint release_rule_api_levels.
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
