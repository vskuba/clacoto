"""Step `services`: the programs of the new environment start and its services answer on spare ports.

Search: check services of a release on spare ports, installed launcher check before release.
Documentation: pipeline
"""
from clacoto.deploy_ import deploy_service_live
from clacoto.deploy_.deploy_ship_switch import _ship_dropin_check
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_services(run) -> str:
    """Start the services of `run.python` beside the live ones, then the hook launcher of the plugin.

    Search: services check step of a release.
    """
    if run.pinned:
        return run.pinned
    fault, run.records = deploy_service_live._ship_check_environment(run.python, run.release, run.profile, run.copy, None)
    fault = (fault or deploy_service_live._ship_installed_launcher_check(run.python, run.claude_home, run.profile, None)
             or _ship_dropin_check(run.records))
    if fault:
        raise PipelineStop(str(fault))
    return f'{len(run.records)} service(s) answer on spare ports'
