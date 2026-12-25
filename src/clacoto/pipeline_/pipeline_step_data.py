"""Step `data`: the commands of every package work, and the live version reads what the new one writes.

Search: check package data before release, old version reads new data, can a release be rolled back.
Documentation: pipeline
"""
from pathlib import Path

from clacoto.deploy_.deploy_package_checks import deploy_package_checks_step
from clacoto.deploy_.deploy_ship_release import _ship_current_python, _ship_timeout
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_data(run) -> str:
    """Run the checks and the data proofs of every package, on copies of the data.

    Search: data check step of a release.
    """
    if run.pinned:
        return run.pinned
    live = _ship_current_python(run.data_dir)
    done = deploy_package_checks_step(run.python, live if Path(live).is_file() else '', run.main,
                                      _ship_timeout(run.profile, 'check'), None)
    if done['error']:
        raise PipelineStop(done['error'])
    return f'{len(done["checks"])} commands work, the live version reads {len(done["data"])} kinds of data'
