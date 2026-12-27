"""Roll one switched release back to its previous generation and restore its service units.

Search: rollback release, rollback switch, restore service snapshot, rollback plugin note.
Documentation: pipeline
"""
from clacoto.pipeline_ import pipeline_switch_time
from pathlib import Path
from clacoto.deploy_ import deploy_service_snapshot, deploy_ship_release
from clacoto.deploy_.deploy_addon_jobs import (deploy_addon_jobs_failure,
                                              deploy_addon_jobs_sync)
from clacoto.deploy_.deploy_addon_tokens import deploy_addon_tokens_sync
from clacoto.deploy_.deploy_plugin import deploy_plugin_identity, deploy_plugin_installed_info
from clacoto.deploy_.deploy_ship_release import DEPLOY_SHIP_RELEASE_DIR
from clacoto.pipeline_.pipeline import PipelineStop


def pipeline_step_rollback(run) -> str:
    """Switch back to the previous generation and restore the snapshot taken before the switch.

    Search: rollback release, rollback switch, restore service snapshot.
    """
    return _ship_release_rollback(
        run, run.res, run.log, run.main, run.data_dir, run.payload, run.claude_home,
        run.rollback_previous, run.rollback_reason, run.profile)


def _ship_plugin_state(main, claude_home=None):
    """The installed plugin key, version and commit; empty when there is no plugin repo."""
    if not main:
        return {}
    try:
        identity = deploy_plugin_identity(main)
    except Exception:                                # noqa: BLE001 — rollback still reports the rest
        return {}
    if not identity.get('plugin_repo'):
        return {}
    key = str(identity.get('key') or '')
    if not key:
        return {}
    try:
        info = deploy_plugin_installed_info(main, claude_home)
    except Exception:                                # noqa: BLE001 — report the plugin key only
        return {'key': key, 'installed': False, 'version': '', 'commit': ''}
    return {'key': key, 'installed': bool(info.get('installed')),
            'version': str(info.get('version') or ''),
            'commit': str(info.get('commit') or '')}


def _ship_plugin_rollback_note(main, claude_home, env_stamp):
    """The line that says the plugin copy stays where it is while the environment rolls back."""
    got = _ship_plugin_state(main, claude_home)
    if not got:
        return ''
    key = got['key']
    if not got.get('installed'):
        return f'plugin {key} is not installed; environment current is {env_stamp}'
    parts = []
    if got.get('version'):
        parts.append(f'version {got["version"]}')
    if got.get('commit'):
        parts.append(f'commit {got["commit"][:12]}')
    installed = ' and '.join(parts) or 'an unknown version'
    return (f'plugin {key} stays at {installed} (not downgraded) while environment '
            f'current is {env_stamp}')


def _ship_release_rollback(run, res, log, main, data_dir, payload, claude_home, previous,
                           reason, profile=None):
    """Switch back, restore the snapshot and record the rollback row in the release list."""
    started = pipeline_switch_time.pipeline_switch_time_monotonic()
    if not previous:
        message = f'rollback impossible: there is no previous release ({reason})'
        deploy_ship_release._ship_release_mark(data_dir, payload, 'failed', message)
        res['error'] = message
        raise PipelineStop(message, reason='rollback_unavailable')
    try:
        switched = deploy_ship_release.claude_plugin_venv_release_switch(str(data_dir), previous)
    except Exception as bad:                         # noqa: BLE001 — rollback switch failure is a row
        switched = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(switched, dict):
        switched = {'ok': bool(switched)}
    if switched.get('ok') is not True:
        message = f'rollback switch to {previous} failed: {switched.get("error") or reason}'
        deploy_ship_release._ship_release_mark(data_dir, payload, 'failed', message)
        res['error'] = message
        raise PipelineStop(message, reason='rollback_failed')
    target = ''
    tokens = {'ok': False, 'error': ''}
    try:
        target = deploy_ship_release._ship_current_python(str(data_dir))
        if target and Path(target).is_file():
            tokens = deploy_addon_tokens_sync(target, timeout=30.0,
                                              log=getattr(run, 'log', None))
    except Exception:                                # noqa: BLE001 — token sync never breaks rollback
        pass
    restore_error = deploy_service_snapshot._ship_service_restore_snapshot(
        res, log, main, data_dir, payload, profile or {})
    if isinstance(tokens, dict) and tokens.get('ok') is True:
        try:
            deploy_addon_jobs_sync(target, data_dir=str(data_dir), timeout=30.0,
                                   log=getattr(run, 'log', None))
        except Exception as bad:                 # noqa: BLE001 — jobs never break rollback
            deploy_addon_jobs_failure(
                '<environment>', '<jobs>',
                f'add-on jobs step failed: {type(bad).__name__}: {bad}',
                log=getattr(run, 'log', None))
    note = _ship_plugin_rollback_note(main, claude_home, previous)
    rolled_back = f'rolled back to {previous}: {reason}'
    if note:
        rolled_back += f'; {note}'
    message = rolled_back
    if restore_error:
        message += f'; after rollback: {restore_error}'
    deploy_ship_release._ship_release_mark(data_dir, payload, 'rolled_back', message)
    res['release'].update(result='rolled_back')
    deploy_ship_release._ship_release_event(
        main, 'rollback', payload,
        deploy_ship_release._ship_read_release(
            Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous}.json'),
        'rolled_back')
    if restore_error:
        run.rollback_restore_row = {
            'step': 'rollback_restore', 'result': 'failed',
            'sec': round(pipeline_switch_time.pipeline_switch_time_monotonic() - started, 3),
            'detail': f'after rollback: {restore_error}', 'reason': 'rollback_restore_failed',
            'error': restore_error, 'tail': restore_error}
    res['error'] = message
    return rolled_back
