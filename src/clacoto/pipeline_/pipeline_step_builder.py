"""Build the new release environment beside the current one.

Search: build release environment, release build timeout, build release list.
Documentation: pipeline
"""
from clacoto.pipeline_ import pipeline_switch_time
from clacoto.deploy_ import deploy_ship_release
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def pipeline_step_builder(run) -> str:
    """Build the release generation and remember its interpreter for the check.

    Search: build release environment, release build timeout, build release list.
    """
    if getattr(run, 'range_error', ''):
        run.res['error'] = run.range_error
        raise PipelineStop(run.range_error, reason='range_excluded')
    if run.skip_steps.get('build'):
        reason, detail = run.skip_steps['build']
        raise PipelineSkip(reason, detail)
    if run.dry_run:
        raise PipelineSkip(
            'dry-run', f'build release environment beside current: {run.payload["stamp"]}')
    return _ship_build_step(run)


def _ship_build_step(run):
    """Build one release list and mark it built; stop with build_failed or build_timeout."""
    started = pipeline_switch_time.pipeline_switch_time_monotonic()
    if run.main:
        run.log.write(f'# build release {run.stamp}')
    timeout = deploy_ship_release._ship_timeout(run.profile, 'build')
    try:
        build = deploy_ship_release.claude_plugin_venv_release_build(
            str(run.data_dir), run.payload, timeout=timeout)
    except Exception as bad:                         # noqa: BLE001 — builder failure is a row
        build = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(build, dict):
        build = {'ok': False, 'error': f'builder returned {type(build).__name__}'}
    if build.get('ok') is not True:
        message = build.get('error') or 'release environment build failed'
        if pipeline_switch_time.pipeline_switch_time_monotonic() - started > timeout:
            message = f'build timed out after {timeout:g} s: {message}'
        deploy_ship_release._ship_release_mark(run.data_dir, run.payload, 'failed', message)
        run.res['error'] = message
        run.res['release'].update(result='failed')
        raise PipelineStop(message, tail=str(build.get('log') or message),
                           reason='build_failed')
    build_sec = pipeline_switch_time.pipeline_switch_time_monotonic() - started
    if build_sec > timeout:
        message = (f'build timed out after {timeout:g} s '
                   f'(builder returned after {build_sec:.1f} s)')
        deploy_ship_release._ship_release_mark(run.data_dir, run.payload, 'failed', message)
        run.res['error'] = message
        run.res['release'].update(result='failed')
        raise PipelineStop(message, reason='build_timeout')
    deploy_ship_release._ship_release_mark(run.data_dir, run.payload, 'built', '')
    run.env_python = str(build.get('python') or '')
    return (str(build.get('detail') or build.get('path') or build.get('target')
                or f'built {run.stamp}'))
