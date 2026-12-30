"""Step `versions`: the list of the new environment — the live one with this state in it.

Search: release list check step, do package versions fit together before release.
Documentation: pipeline
"""
from clacoto.deploy_.deploy_ship_release import (
    _ship_check_ranges,
    _ship_core_version,
    _ship_new_release,
    _ship_package_roots,
    _ship_pinned_consumer_conflicts,
    _ship_release_prepare,
    _ship_release_stamp,
)
from clacoto.pipeline_.pipeline import PipelineStop
from clacoto_tools.git_.git_ref import git_ref_rev_parse


def pipeline_step_versions(run) -> str:
    """Put the release list into `run.release`; a version outside a range or a conflict of pins stops.

    Search: versions check step of a release.
    """
    head = git_ref_rev_parse(run.copy, 'HEAD')
    ready = _ship_release_prepare(run.data_dir, run.package, head, run.claude_home, False)
    rows = [dict(one) for one in ready['merged']]
    if not rows:
        run.pinned = 'nothing is installed on this machine'
        return run.pinned
    if _ship_pinned_consumer_conflicts(run.package, head, ready['roots'], rows):
        run.pinned = 'an installed package pins another commit of this library, so it is not installed by itself'
        return run.pinned
    fault = _ship_check_ranges(_ship_package_roots(run.package), rows) or ready.get('locked_error')
    if fault:
        raise PipelineStop(str(fault))
    for row in rows:
        if row.get('commit') == head:
            # Not pushed yet, and on no branch: only the copy, whose HEAD it is, gives it to an installer.
            row['source'] = run.copy.as_uri()
    stamp = _ship_release_stamp(rows, ready['locked'], _ship_core_version(rows))
    run.release = _ship_new_release(stamp, rows, ready['locked'], run.folder / 'releases' / f'{stamp}.json')
    return f'{len(rows)} packages fit together'
