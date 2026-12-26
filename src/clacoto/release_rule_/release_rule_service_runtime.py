"""The service_runtime release rule: one specification, findings when it does not hold.

Search: service_runtime rule, deploy lint service_runtime, release rule service_runtime.
Documentation: deploy_lint
"""
from clacoto_tools.proc_.proc_ps import proc_ps_list
from clacoto_tools.systemd_.systemd_status import systemd_status_get
from clacoto.release_rule_.release_rule_generation import _lint_current_generation_stamp
from clacoto.release_rule_.release_rule_service_live import _lint_live_service_records, _lint_process_generation
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_service_runtime(context):
    """A running process comes from the current runtime generation.
    Search: release_rule_service_runtime release rule, deploy lint release_rule_service_runtime.
    """
    data = context['data']
    found = []
    for record, _package in _lint_live_service_records(context):
        if record.schedule:
            continue
        name = record.name
        unit = f'{name}.service'
        try:
            status = systemd_status_get(unit, user=True)
        except Exception as bad:                         # noqa: BLE001 — probe failure is a stop
            found.append(_lint_finding(
                str(data), f"cannot read running state of {unit}: {bad}",
                'make systemd status readable for the service'))
            continue
        state = status.get('state') if isinstance(status, dict) else 'unknown'
        pid = int(status.get('pid') or 0) if isinstance(status, dict) else 0
        if state != 'active' or pid <= 0:
            found.append(_lint_finding(
                str(data), f"service '{name}' process runs from the runtime environment, "
                f"found no running process (state {state!r}, pid {pid})",
                'start the service from the current runtime environment'))
            continue
        rows, error = proc_ps_list(limit=0)
        cmdline = next((str(row.get('cmdline') or '') for row in rows or []
                        if row.get('pid') == pid), '')
        if not cmdline:
            why = f': {error}' if error else ''
            found.append(_lint_finding(
                f'/proc/{pid}/cmdline',
                f'cannot read the command line of {unit} (pid {pid}){why}',
                'let the service run so its interpreter can be checked'))
            continue
        generation = _lint_process_generation(pid, data, cmdline)
        current = _lint_current_generation_stamp(data)
        if generation is not None and generation == current:
            continue
        if generation is None:
            found.append(_lint_finding(
                f'/proc/{pid}/cmdline',
                f'service {unit} process generation cannot be told from the current '
                f'{current or "?"}: {cmdline[:120]}',
                'restart the service from the current runtime environment'))
            continue
        found.append(_lint_finding(
            f'/proc/{pid}/cmdline',
            f"service '{name}' process runs generation {generation or 'an older one'}, "
            f'not the current {current or "?"}: {cmdline[:120]}',
            'restart the service from the current runtime environment'))
    return found
