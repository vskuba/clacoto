"""The services_declare_cleanly release rule: one specification, findings when it does not hold.

Search: services_declare_cleanly rule, deploy lint services_declare_cleanly, release rule services_declare_cleanly.
Documentation: deploy_lint
"""
from clacoto.release_rule_.release_part_service import _lint_service_files, _lint_service_records
from clacoto.release_rule_.release_part_base import _lint_finding, _lint_relative

def release_rule_service_declarations(context):
    """Search: services_declare_cleanly rule, deploy lint services_declare_cleanly."""
    root = context['repo']
    records, found = [], []
    for path in sorted(_lint_service_files(root)):
        relative = _lint_relative(root, path)
        rows, error = _lint_service_records(path)
        if error:
            found.append(_lint_finding(relative, error,
                                       'make every ServiceRecord literal and valid'))
        records.extend(one for one in rows if one.get('record') is not None)
    seen_name, seen_port = {}, {}
    for row in records:
        name, relative, record = row['name'], row['file'], row['record']
        if name in seen_name:
            found.append(_lint_finding(
                relative,
                f"service name {name!r} is declared again (first in {seen_name[name]})",
                'give each service a unique name'))
        else:
            seen_name[name] = relative
        if record.port:
            if record.port in seen_port:
                found.append(_lint_finding(
                    relative,
                    f"service port {record.port} is declared again (first in "
                    f"{seen_port[record.port]})",
                    'give each service a unique port'))
            else:
                seen_port[record.port] = relative
    declared = {f'{row["name"]}.service' for row in records}
    declared |= {f'{row["name"]}.timer' for row in records}
    for row in records:
        for unit in row['record'].replaces:
            if unit in declared:
                found.append(_lint_finding(
                    row['file'],
                    f"service {row['name']!r} replaces declared service unit {unit}",
                    'replaces names only units no declared service owns'))
    return found
