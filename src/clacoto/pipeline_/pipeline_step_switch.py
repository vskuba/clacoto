"""Switch the current release generation after the new environment is checked.

Search: switch release environment, release lock replaced, switch timeout.
Documentation: pipeline
"""
from clacoto.pipeline_ import pipeline_switch_time
from pathlib import Path
from clacoto.deploy_.deploy_addon_tokens import deploy_addon_tokens_sync
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_RELEASE_DIR,
    DEPLOY_SHIP_RELEASE_LOCK,
    DEPLOY_SHIP_VENVS_DIR,
    _ship_release_lock_still,
)
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def pipeline_step_switch(run) -> str:
    """Point `current` at the stamped release generation and record its previous one.

    Search: switch release environment, release lock replaced, switch timeout.
    """
    if run.skip_steps.get('switch'):
        reason, detail = run.skip_steps['switch']
        raise PipelineSkip(reason, detail)
    return _ship_switch_step(run)


def _sync_addon_tokens(data_dir, run_python, log=None) -> dict:
    """Give installed add-ons of the now-current environment their tokens; failure-soft."""
    try:
        target = deploy_ship_release._ship_current_python(str(data_dir))
    except Exception:                                # noqa: BLE001 — token sync never breaks switch
        target = ''
    if not target or not Path(target).is_file():
        target = run_python
    if not target or not Path(target).is_file():
        return {'ok': False, 'error': 'no environment interpreter'}
    try:
        return deploy_addon_tokens_sync(target, timeout=30.0, log=log)
    except Exception as bad:                         # noqa: BLE001 — a switch row stays green
        return {'ok': False, 'error': str(bad)}


def _ship_switch_step(run):
    """Move `current`; a switch timeout asks the caller to roll back after the link moved."""
    started = pipeline_switch_time.pipeline_switch_time_monotonic()
    main, data_dir, payload, stamp = run.main, run.data_dir, run.payload, run.stamp
    previous_stamp = run.previous_stamp
    if previous_stamp and (Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json').is_file() \
            and not (Path(data_dir) / DEPLOY_SHIP_VENVS_DIR / previous_stamp).is_dir():
        message = (f'previous generation {previous_stamp} is missing, so a rollback would '
                   f'have nothing to return to; the machine is still on {previous_stamp}; '
                   f'next: restore the generation, then run the release again')
        deploy_ship_release._ship_release_mark(data_dir, payload, 'failed', message)
        run.res['error'] = message
        run.res['release'].update(result='failed')
        raise PipelineStop(message, reason='previous_missing')
    lock_error = _ship_release_lock_still(
        run.lock_handle, Path(data_dir) / DEPLOY_SHIP_RELEASE_LOCK)
    if lock_error:
        deploy_ship_release._ship_release_mark(data_dir, payload, 'failed', lock_error)
        run.res['error'] = lock_error
        run.res['release'].update(result='failed')
        raise PipelineStop(lock_error, reason='lock_replaced')
    # `previous` is written before the link moves, and is never the own stamp: a switch
    # that returns late still moved `current`, and the next run must know where back is.
    try:
        previous_before = deploy_ship_release._ship_current_stamp(data_dir)
    except RuntimeError:
        previous_before = ''
    if previous_before == stamp:
        previous_before = str(payload.get('previous') or '') if \
            payload.get('previous') != stamp else ''
    if previous_before:
        payload['previous'] = previous_before
        deploy_ship_release._ship_write_release(data_dir, payload)
    try:
        switch = deploy_ship_release.claude_plugin_venv_release_switch(str(data_dir), stamp)
    except Exception as bad:                         # noqa: BLE001 — switch failure is a row
        switch = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(switch, dict):
        switch = {'ok': bool(switch)}
    if switch.get('ok') is not True:
        message = switch.get('error') or 'current switch failed'
        deploy_ship_release._ship_release_mark(data_dir, payload, 'failed', message)
        run.res['error'] = message
        run.res['release'].update(result='failed')
        raise PipelineStop(message, reason='switch_failed')
    switch_previous = switch.get('previous') or previous_before or previous_stamp
    if switch_previous == stamp:
        switch_previous = previous_before
    payload['previous'] = switch_previous
    deploy_ship_release._ship_write_release(data_dir, payload)
    run.switch_previous = switch_previous
    run.switched = True
    if pipeline_switch_time.pipeline_switch_time_monotonic() - started > deploy_ship_release._ship_timeout(run.profile, 'switch'):
        # The link already moved, so the slowness is an after-switch failure: go through
        # the rollback instead of leaving `current` on a release marked failed.
        message = f'switch timed out after {deploy_ship_release._ship_timeout(run.profile, "switch"):g} s'
        previous_payload = deploy_ship_release._ship_read_release(
            Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{switch_previous}.json') \
            if switch_previous else None
        deploy_ship_release._ship_release_event(main, 'switch', payload, previous_payload, 'failed')
        run.rollback_previous = switch_previous
        run.rollback_reason = message
        run.rollback_trigger = 'switch_timeout'
        raise PipelineStop(message, reason='switch_timeout')
    run.res['release'].update(result='checked', previous=switch_previous)
    run.addon_tokens = _sync_addon_tokens(
        data_dir, getattr(run, 'python', '') or '', log=getattr(run, 'log', None))
    return f'current -> {stamp} (previous {switch_previous or "none"})'
