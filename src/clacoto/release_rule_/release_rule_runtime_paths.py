"""The runtime_paths_only_current release rule: one specification, findings when it does not hold.

Search: runtime_paths_only_current rule, deploy lint runtime_paths_only_current, release rule runtime_paths_only_current.
Documentation: deploy_lint
"""
from clacoto.release_rule_.release_rule_env import _lint_runtime_env_references, _lint_runtime_files, _lint_setting_defaults, _lint_setting_files
from clacoto.release_rule_.release_rule_service import _lint_service_files, _lint_service_records
from clacoto.release_rule_.release_rule_base import _lint_finding, _lint_relative, _lint_unique_findings

def release_rule_runtime_paths(context):
    """Search: runtime_paths_only_current rule, deploy lint runtime_paths_only_current."""
    root = context['repo']
    found = []
    for path in _lint_service_files(root):
        relative = _lint_relative(root, path)
        rows, _error = _lint_service_records(path)
        for row in rows:
            record = row.get('record')
            if record is None:
                continue
            for field in ('name', 'description', 'health', 'schedule'):
                value = getattr(record, field)
                bad = _lint_runtime_env_references(value, 'service')
                if bad:
                    found.append(_lint_finding(
                        relative,
                        f"service {record.name!r} field {field!r} points at {bad[0]}",
                        'name the console script and the stable venvs/current path'))
            for key, value in dict(record.env).items():
                bad = _lint_runtime_env_references(value, 'service')
                if bad:
                    found.append(_lint_finding(
                        relative,
                        f"service {record.name!r} env {key!r} points at {bad[0]}",
                        'leave environment paths out of the service record'))
            bad = _lint_runtime_env_references(record.command, 'service')
            if bad:
                found.append(_lint_finding(
                    relative,
                    f"service {record.name!r} command points at {bad[0]}",
                    'name the console script, not an environment path'))
    for path in _lint_runtime_files(root):
        relative = _lint_relative(root, path)
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError as bad:
            found.append(_lint_finding(relative, f'cannot read runtime file: {bad}',
                                       'make the file readable'))
            continue
        low = path.name.lower()
        for number, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith('#'):
                continue
            kind = 'unit' if low.endswith(('.service', '.timer', '.service.tmpl',
                                            '.timer.tmpl')) else 'script'
            bad = _lint_runtime_env_references(line, kind)
            if bad:
                found.append(_lint_finding(
                    relative,
                    f"line {number} points outside venvs/current at {bad[0]}",
                    'use the stable venvs/current path'))
    for path in _lint_setting_files(root):
        relative = _lint_relative(root, path)
        for key, value, line in _lint_setting_defaults(path):
            bad = _lint_runtime_env_references(value, 'setting')
            if bad:
                found.append(_lint_finding(
                    relative,
                    f"setting {key!r} default on line {line} points outside venvs/current "
                    f"at {bad[0]}",
                    'leave environment paths out of setting defaults'))
    return _lint_unique_findings(found)
