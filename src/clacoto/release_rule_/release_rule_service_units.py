"""The service_unit_installed release rule: one specification, findings when it does not hold.

Search: service_unit_installed rule, deploy lint service_unit_installed, release rule service_unit_installed.
Documentation: deploy_lint
"""
from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_timer, systemd_service_record_unit
from clacoto.release_rule_.release_rule_generation import _lint_unit_dir
from clacoto.release_rule_.release_rule_service_live import _lint_live_service_records, _lint_runtime_dir, _lint_service_file_state
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_service_units(context):
    """The installed unit and timer equal the text rendered from the release's record.
    Search: release_rule_service_units release rule, deploy lint release_rule_service_units.
    """
    data = context['data']
    runtime = _lint_runtime_dir(data)
    unit_dir = _lint_unit_dir()
    found = []
    for record, _package in _lint_live_service_records(context):
        name = record.name
        try:
            expected = systemd_service_record_unit(record, runtime)
            timer = systemd_service_record_timer(record, runtime) if record.schedule else ''
        except Exception as bad:                         # noqa: BLE001 — a broken record is a stop
            found.append(_lint_finding(
                str(unit_dir / f'{name}.service'),
                f"service '{name}' unit cannot be rendered: {type(bad).__name__}: {bad}",
                'fix the record or install its console script in the current runtime'))
            continue
        unit = unit_dir / f'{name}.service'
        problem = _lint_service_file_state(unit, expected)
        if problem:
            found.append(_lint_finding(
                str(unit), f"installed unit {unit.name} for service '{name}' {problem}",
                'run the release tool to install the unit rendered from the record'))
        if record.schedule:
            path = unit_dir / f'{name}.timer'
            problem = _lint_service_file_state(path, timer)
            if problem:
                found.append(_lint_finding(
                    str(path), f"installed timer {path.name} for service '{name}' {problem}",
                    'run the release tool to install the timer rendered from the record'))
    return found
