"""Check the live environment and service health after restart.

Search: live check release, live environment probe, live service health.
Documentation: pipeline
"""
from clacoto.pipeline_ import pipeline_switch_time
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_ import deploy_service_live
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def pipeline_step_live(run) -> str:
    """Probe the live environment and services; a red check stops before publish.

    Search: live check release, live environment probe, live service health.
    """
    if run.skip_steps.get('live_check'):
        reason, detail = run.skip_steps['live_check']
        raise PipelineSkip(reason, detail)
    if run.dry_run:
        raise PipelineSkip('dry-run', 'check the live environment and service health')
    return _ship_live_step(run)


def _ship_live_step(run):
    """Run the after-switch live probe and mark the step in the release list."""
    started = pipeline_switch_time.pipeline_switch_time_monotonic()
    env_python = deploy_ship_release._ship_current_python(run.data_dir)
    error = deploy_service_live._ship_environment_probe(
        env_python, run.main, run.profile, post_switch=True)
    if not error:
        error = deploy_service_live._ship_service_live(
            run.records or [], run.payload or run.res.get('release') or {},
            run.data_dir, run.profile, run.main, run.log)
    if isinstance(error, tuple):
        error, still = error
    else:
        still = []
    if error:
        run.res['error'] = error
        raise PipelineStop(error, reason='live_check_red')
    detail = deploy_service_live._ship_check_detail(env_python, run.records or [])
    if still:
        detail += '; still old: ' + ', '.join(still)
    deploy_ship_release._ship_after_mark(run.data_dir, run.payload, 'live_check')
    return detail
