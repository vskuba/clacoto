"""The service_active release rule: one specification, findings when it does not hold.

Search: service_active rule, deploy lint service_active, release rule service_active.
Documentation: deploy_lint
"""
from clacoto_tools.systemd_.systemd_status import systemd_status_get
from clacoto.release_rule_.release_rule_generation import _lint_unit_dir
from clacoto.release_rule_.release_rule_service_live import _lint_live_service_records
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_service_active(context):
    """The declared unit is active; a scheduled service is checked by its timer.
    Search: release_rule_service_active release rule, deploy lint release_rule_service_active.
    """
    data = context['data']
    unit_dir = _lint_unit_dir()
    found = []
    for record, _package in _lint_live_service_records(context):
        unit = f'{record.name}.timer' if record.schedule else f'{record.name}.service'
        try:
            status = systemd_status_get(unit, user=True)
        except Exception as bad:                         # noqa: BLE001 — probe failure is a stop
            found.append(_lint_finding(
                str(unit_dir / unit), f"cannot read running state of {unit}: {bad}",
                'make systemd status readable for the service'))
            continue
        state = status.get('state') if isinstance(status, dict) else 'unknown'
        if state != 'active':
            found.append(_lint_finding(
                str(unit_dir / unit),
                f"service '{record.name}' unit {unit} is not active (state {state!r})",
                'start the unit or inspect its journal'))
    return found
