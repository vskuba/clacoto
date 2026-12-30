"""Step `landing`: the whole landing into a copy — merge, rules, tests, neighbours, commit author.

Search: check the landing of a branch, integrate without landing step.
Documentation: pipeline
"""
from clacoto.deploy_.deploy_integrate import deploy_integrate, deploy_integrate_format
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_landing(run) -> str:
    """Integrate the branches without landing them; the integrated commit goes to `run.landed`.

    Search: landing check step.
    """
    got = deploy_integrate(str(run.main), run.refs, worktree_root=str(run.work_root))
    if not got.get('ok'):
        raise PipelineStop(f'{got.get("error") or "the landing failed"} (full output: {got.get("log") or "-"})',
                           deploy_integrate_format(got))
    run.landed = got['head']
    return f'{len(got.get("ahead") or [])} commit(s), ' + ', '.join(
        f'{one["step"]} {one["sec"]:.2f}s' for one in got['steps'] if one['result'] == 'ok')
