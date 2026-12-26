"""The service_health_live release rule: one specification, findings when it does not hold.

Search: service_health_live rule, deploy lint service_health_live, release rule service_health_live.
Documentation: deploy_lint
"""
from clacoto.deploy_.deploy_meta import deploy_meta_normalize_name
from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_health_ask
import json
from clacoto.release_rule_.release_rule_generation import _lint_installed_versions
from clacoto.release_rule_.release_rule_service_live import _lint_live_service_records, _lint_runtime_dir, _lint_service_package
from clacoto.release_rule_.release_rule_base import _lint_finding

def release_rule_service_health(context):
    """The health address answers 200 with the service name and the installed version.
    Search: release_rule_service_health release rule, deploy lint release_rule_service_health.
    """
    data = context['data']
    runtime = _lint_runtime_dir(data)
    installed = _lint_installed_versions(runtime / 'bin' / 'python')
    found = []
    for record, package in _lint_live_service_records(context):
        if not record.port:
            continue
        answer = systemd_service_record_health_ask(record)
        url = answer.get('url') or record.health
        name = record.name
        if not answer.get('ok'):
            status = answer.get('status')
            reason = (f'HTTP {status}' if status is not None
                      else (answer.get('reason') or 'no answer'))
            found.append(_lint_finding(
                str(data), f"service '{name}' health {url} answers 200, found {reason}",
                answer.get('reason') or 'the health address did not answer 200'))
            continue
        payload = answer.get('json')
        if payload is None and isinstance(answer.get('body'), str):
            try:
                payload = json.loads(answer['body'])
            except ValueError:
                payload = None
        if not isinstance(payload, dict):
            found.append(_lint_finding(
                str(data), f"service '{name}' health {url} answers 200 JSON {{service, version}}, "
                f"found body {answer.get('body', '')!r}",
                'answer /health with 200 and {"service", "version"}'))
            continue
        if payload.get('service') != name:
            found.append(_lint_finding(
                str(data), f"service '{name}' health JSON service field '{name}', "
                f"found service {payload.get('service')!r}",
                'name this service in its health answer'))
        owner = package or _lint_service_package(name, list(installed))
        version = installed.get(deploy_meta_normalize_name(owner), '') if owner else ''
        if not owner or not version:
            found.append(_lint_finding(
                str(data), f"service '{name}' health version is unknown for package {owner!r} "
                f'in {runtime}',
                'install the package whose version the health answer reports'))
        elif payload.get('version') != version:
            found.append(_lint_finding(
                str(data), f"service '{name}' health version {version}, "
                f"found version {payload.get('version')!r}",
                'restart the service from the current runtime environment'))
    return found
