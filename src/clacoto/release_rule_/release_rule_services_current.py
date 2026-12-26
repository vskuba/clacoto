"""The services_run_current release rule: one specification, findings when it does not hold.

Search: services_run_current rule, deploy lint services_run_current, release rule services_run_current.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_RELEASE_DIR, _ship_current_release
from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_discover
from clacoto.release_rule_.release_part_generation import _lint_unit_dir
from clacoto.release_rule_.release_part_service_live import _lint_declared_timer, _lint_declared_unit, _lint_declared_unit_names, _lint_file_outside_refs, _lint_machine_command_files, _lint_running_service
from clacoto.release_rule_.release_part_base import _lint_finding, _lint_unique_findings

def release_rule_services_current(context):
    """Search: services_run_current rule, deploy lint services_run_current."""
    data = context['data']
    payload = _ship_current_release(data) or {}
    stored = payload.get('services') if isinstance(payload.get('services'), dict) else None
    if stored is not None and isinstance(stored.get('records'), list):
        raw = stored['records']
        error = ''
    else:
        got = systemd_service_record_discover()
        raw = [one for one in got.get('records') or [] if hasattr(one, 'name')]
        raw = [{'name': one.name, 'command': one.command, 'schedule': one.schedule,
                'replaces': list(one.replaces)} for one in raw]
        error = '; '.join(f"{one.get('package', '?')}: {one.get('reason', '?')}"
                          for one in got.get('errors') or [] if isinstance(one, dict))
    found = []
    ours = _lint_declared_unit_names(raw)
    if error:
        found.append(_lint_finding(
            str(data / DEPLOY_SHIP_RELEASE_DIR),
            f'declared services cannot all be read: {error}',
            'fix the broken service declaration entry point'))
    unit_dir = _lint_unit_dir()
    for one in raw:
        if not isinstance(one, dict) or not one.get('name'):
            found.append(_lint_finding(
                str(unit_dir), f'declared service row is malformed: {one!r}',
                'store one valid service record per row'))
            continue
        name = str(one['name'])
        unit = unit_dir / f'{name}.service'
        found.extend(_lint_declared_unit(unit, name, data, one))
        if one.get('schedule'):
            timer = unit_dir / f'{name}.timer'
            found.extend(_lint_declared_timer(timer, name))
        else:
            found.extend(_lint_running_service(name, data))
    for path, kind, text in _lint_machine_command_files(context, ours):
        found.extend(_lint_file_outside_refs(path, kind, data, text))
    return _lint_unique_findings(found)
