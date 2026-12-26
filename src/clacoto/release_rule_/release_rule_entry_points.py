"""The entry_points_exist release rule: one specification, findings when it does not hold.

Search: entry_points_exist rule, deploy lint entry_points_exist, release rule entry_points_exist.
Documentation: deploy_lint
"""
from clacoto.release_rule_.release_rule_base import _lint_attr_defined, _lint_finding, _lint_module_file, _lint_pyproject, _lint_relative

def release_rule_entry_points(context):
    """Every entry point leads to an existing module and a name it defines.
    Search: release_rule_entry_points release rule, deploy lint release_rule_entry_points.
    """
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
