"""Step `environment`: the new environment, really built in the temporary folder of the check.

Search: build release environment without switching, check that the environment builds.
Documentation: pipeline
"""
from clacoto.deploy_ import deploy_ship_release
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_environment(run) -> str:
    """Build the environment of `run.release`; its interpreter goes to `run.python`.

    Search: build check step of a release.
    """
    if run.pinned:
        return run.pinned
    built = deploy_ship_release.claude_plugin_venv_release_build(
        str(run.folder), run.release, timeout=deploy_ship_release._ship_timeout(run.profile, 'build'))
    if built.get('ok') is not True:
        raise PipelineStop(str(built.get('error') or 'the environment was not built'), str(built.get('log') or ''))
    run.python = str(built['python'])
    return 'built beside the live one'
