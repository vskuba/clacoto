"""The script_names_unique release rule: one specification, findings when it does not hold.

Search: script_names_unique rule, deploy lint script_names_unique, release rule script_names_unique.
Documentation: deploy_lint
"""
from clacoto.release_rule_.release_rule_base import _lint_finding, _lint_pyproject

def release_rule_script_names(context):
    """No console script name is declared by two packages of the repository.
    Search: release_rule_script_names release rule, deploy lint release_rule_script_names.
    """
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
