"""Step `verdict`: keep "this commit is checked" for the landed commit.

Search: verdict keep checked commit, deploy verdict put, checked mark before push.
Documentation: pipeline
"""
from clacoto.deploy_.deploy_verdict import deploy_verdict_put
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_verdict(run) -> str:
    """Keep the checked mark only when the precheck really passed.

    Search: verdict step, checked mark for landed commit.
    """
    if not run.land:
        return ''
    try:
        _verdict(run.res, run.main)
    except Exception as err:  # noqa: BLE001 — a crash propagates, as before
        run.crash = err
        raise PipelineStop(str(err)) from err
    run.verdict_done = True
    return ''


def _verdict(res: dict, main) -> None:
    """Keep "this commit is checked" for the landed commit: the hook before a push reads it and runs nothing.

    Only a landing whose precheck really passed says so; a repository without one stays unchecked.
    """
    if any(one['step'] == 'precheck' and one['result'] == 'ok' for one in res['steps']):
        deploy_verdict_put(main, stopped=0, by='deploy_integrate')
