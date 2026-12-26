"""The packages_declare_checks_and_data release rule: one specification, findings when it does not hold.

Search: packages_declare_checks_and_data rule, deploy lint packages_declare_checks_and_data, release rule packages_declare_checks_and_data.
Documentation: deploy_lint
"""
from pathlib import Path
import tomllib
from clacoto.release_rule_.release_part_packages import _lint_package_commands, _lint_package_pyprojects, _lint_package_records, _lint_package_writes_data
from clacoto.release_rule_.release_part_base import _lint_finding, _lint_relative

def release_rule_package_declarations(context):
    """Search: packages_declare_checks_and_data rule, deploy lint packages_declare_checks_and_data."""
    root = Path(context['repo'])
    found = []
    for pyproject in _lint_package_pyprojects(root):
        relative = _lint_relative(root, pyproject)
        try:
            data = tomllib.loads(pyproject.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        project = data.get('project') if isinstance(data, dict) else None
        if not isinstance(project, dict):
            continue
        name = str(project.get('name') or '').strip()
        if not name:
            continue
        points = project.get('entry-points')
        points = points if isinstance(points, dict) else {}
        has_check = _lint_package_records(points.get('clacoto.checks'),
                                          '.check_.checks', 'CHECKS')
        has_data = _lint_package_records(points.get('clacoto.data'),
                                         '.data_.data', 'DATA')
        if _lint_package_commands(project) and not has_check:
            found.append(_lint_finding(
                relative,
                f'package {name!r} has commands but declares no check',
                'declare clacoto.checks -> <package>.check_.checks:CHECKS with at least '
                'one CheckRecord naming a command, a time limit and a good answer'))
        if _lint_package_writes_data(pyproject.parent, name) and not has_data:
            found.append(_lint_finding(
                relative,
                f'package {name!r} writes data but declares no data record',
                'declare clacoto.data -> <package>.data_.data:DATA with the kept files '
                'or folders, the new write command and the previous read command'))
    return found
