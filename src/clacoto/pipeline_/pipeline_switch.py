"""The release switch: one pipeline from the release list through cleanup.

Search: release switch pipeline, resume after switch, rollback after switch, release lock.
Documentation: pipeline
"""
from clacoto.pipeline_ import pipeline_switch_time
from dataclasses import dataclass, field
from pathlib import Path
from clacoto.deploy_ import deploy_service_live, deploy_ship_release
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_RELEASE_DIR,
    _ship_lock_release,
    _ship_package_roots,
    _ship_previous_live_stamp,
    _ship_read_release,
    _ship_release_event,
    _ship_release_lock_acquire,
    _ship_release_mark,
)
from clacoto.deploy_.deploy_integrate import (
    deploy_integrate_shared_row,
    deploy_integrate_shared_tail,
)
from clacoto.pipeline_.pipeline import PipelineStep, PipelineStop, pipeline_run
from clacoto.pipeline_.pipeline_step_build import pipeline_step_build
from clacoto.pipeline_.pipeline_step_check import pipeline_step_check
from clacoto.pipeline_.pipeline_step_cleanup import pipeline_step_cleanup
from clacoto.pipeline_.pipeline_step_list import pipeline_step_list
from clacoto.pipeline_.pipeline_step_live import pipeline_step_live
from clacoto.pipeline_.pipeline_step_publish import pipeline_step_publish
from clacoto.pipeline_.pipeline_step_restart import pipeline_step_restart
from clacoto.pipeline_.pipeline_step_rollback import pipeline_step_rollback
from clacoto.pipeline_.pipeline_step_switch import pipeline_step_switch

PIPELINE_SWITCH_BRANCH = 'switch'
PIPELINE_SWITCH_STEPS = (
    PipelineStep('release_list', PIPELINE_SWITCH_BRANCH, pipeline_step_list),
    PipelineStep('build', PIPELINE_SWITCH_BRANCH, pipeline_step_build),
    PipelineStep('check', PIPELINE_SWITCH_BRANCH, pipeline_step_check),
    PipelineStep('switch', PIPELINE_SWITCH_BRANCH, pipeline_step_switch),
    PipelineStep('restart', PIPELINE_SWITCH_BRANCH, pipeline_step_restart),
    PipelineStep('live_check', PIPELINE_SWITCH_BRANCH, pipeline_step_live),
    PipelineStep('publish', PIPELINE_SWITCH_BRANCH, pipeline_step_publish),
    PipelineStep('cleanup', PIPELINE_SWITCH_BRANCH, pipeline_step_cleanup),
)


@dataclass
class PipelineSwitch:
    """What the release switch steps share: the result, the release list and the decisions."""

    res: dict
    log: object
    main: str
    head: str
    profile: dict
    data_dir: str
    claude_home: object
    update: bool
    dry_run: bool
    roots: list = field(default_factory=list)
    lock_handle: object = None
    lock_path: str = ''
    payload: dict = field(default_factory=dict)
    stamp: str = ''
    previous_stamp: str = ''
    state: str = ''
    existing: dict = field(default_factory=dict)
    release_path: object = None
    skip_steps: dict = field(default_factory=dict)
    records: object = None
    env_python: str = ''
    range_error: str = ''
    service_roots: list = field(default_factory=list)
    pinned_library: bool = False
    switched: bool = False
    switch_previous: str = ''
    rollback_previous: str = ''
    rollback_reason: str = ''
    rollback_trigger: str = ''
    failure_row: dict = None


def pipeline_switch_run(res, log, main, head, profile, data_dir, claude_home, update,
                        dry_run) -> bool:
    """Run the release switch pipeline under the release lock; return whether it ended green.

    Search: release switch pipeline, resume after switch, rollback after switch, release lock.
    """
    started = pipeline_switch_time.pipeline_switch_time_monotonic()
    roots = _ship_package_roots(main) if main else []
    try:
        if dry_run:
            run = PipelineSwitch(
                res=res, log=log, main=main, head=head, profile=profile or {},
                data_dir=data_dir, claude_home=claude_home, update=update, dry_run=True,
                roots=list(roots or []))
            return _pipeline_switch_execute(run, started)
        lock_handle, lock_path = _ship_release_lock_acquire(data_dir, main, res)
        if lock_handle is None:
            deploy_integrate_shared_row(
                res, 'lock', started, 'failed',
                f'another release is running: {lock_path}', reason='release_locked',
                error=str(lock_path))
            res['error'] = f'another release is running: {lock_path}'
            return False
        res['lock'] = str(lock_path)
        run = PipelineSwitch(
            res=res, log=log, main=main, head=head, profile=profile or {},
            data_dir=data_dir, claude_home=claude_home, update=update, dry_run=False,
            roots=list(roots or []), lock_handle=lock_handle, lock_path=str(lock_path))
        try:
            return _pipeline_switch_execute(run, started)
        finally:
            _ship_lock_release(lock_handle)
    except Exception as bad:                         # noqa: BLE001 — release failure is a row
        message = str(bad) or type(bad).__name__
        res['error'] = message
        res['tail'] = deploy_integrate_shared_tail(f'{type(bad).__name__}: {bad}')
        if not any(one['result'] == 'failed' for one in res['steps']):
            deploy_integrate_shared_row(
                res, 'release', started, 'failed', message, reason='release_error',
                error=message, tail=res['tail'])
        log.write(f'FAILED release: {message}')
        return False


def _pipeline_switch_row(res, row):
    """Append one pipeline row in the shared deploy shape."""
    clean = {'step': row['step'], 'result': row['result'], 'sec': row.get('sec', 0.0),
             'detail': row.get('detail') or '', 'reason': row.get('reason') or '',
             'error': row.get('error') or ''}
    if row.get('tail'):
        clean['tail'] = row['tail']
    res['steps'].append(clean)


def _pipeline_switch_execute(run, started):
    """Run the one branch, normalize its rows and make the one rollback decision."""
    rows = pipeline_run(PIPELINE_SWITCH_STEPS, run)
    rows = [row for row in rows
            if not (row['result'] == 'skipped' and str(row.get('reason') or '').startswith('after '))]
    if run.pinned_library:
        return True
    if run.failure_row:
        for row in rows:
            if row['result'] == 'failed':
                row['detail'] = run.failure_row.get('detail', row.get('detail', ''))
                row['error'] = run.failure_row.get('error', row.get('error', ''))
                if run.failure_row.get('tail'):
                    row['tail'] = run.failure_row['tail']
                else:
                    row.pop('tail', None)
    if run.dry_run:
        rows = [row for row in rows if row['step'] != 'cleanup']
    for row in rows:
        _pipeline_switch_row(run.res, row)
    failed = [row for row in rows if row['result'] == 'failed']
    if failed:
        return _pipeline_switch_failed(run, failed[0])
    if run.dry_run:
        if not run.res.get('next'):
            run.res['next'] = deploy_service_live._ship_after_release_next(run.records or [])
        return True
    if run.state == 'live':
        return True
    if run.state == 'after_switch':
        _ship_release_mark(run.data_dir, run.payload, 'live', '')
        run.res['release'].update(result='live')
        return True
    _ship_release_mark(run.data_dir, run.payload, 'live', '')
    run.res['release'].update(result='live')
    _ship_release_event(
        run.main, 'switch', run.payload,
        _ship_read_release(Path(run.data_dir) / DEPLOY_SHIP_RELEASE_DIR
                           / f'{run.switch_previous}.json') if run.switch_previous else None,
        'live', [one for one in run.res['steps'] if one.get('step') != 'cleanup'])
    return True


def _pipeline_switch_failed(run, row):
    """Apply one failure row's effect and the one rollback decision."""
    step, reason = row['step'], str(row.get('reason') or '')
    message = row.get('error') or row.get('detail') or ''
    if step == 'publish':
        run.res['error'] = message
        run.res['next'] = (f'cct deploy_.deploy_ship {run.main} --resume' if run.main
                           else 'cct deploy_.deploy_ship <repo> --resume')
        run.res['release'].update(result='checked')
        if run.switched:
            _ship_release_event(
                run.main, 'switch', run.payload,
                _ship_read_release(Path(run.data_dir) / DEPLOY_SHIP_RELEASE_DIR
                                   / f'{run.switch_previous}.json')
                if run.switch_previous else None, 'checked')
        return False
    if step == 'switch' and reason == 'switch_timeout':
        run.rollback_previous = run.rollback_previous or run.switch_previous
        run.rollback_reason = str(row.get('detail') or message)
        return _pipeline_switch_rollback(run)
    if step in ('restart', 'live') or (step == 'live_check'):
        run.rollback_previous = (str(run.payload.get('previous') or '')
                                 or _ship_previous_live_stamp(run.data_dir, run.stamp))
        run.rollback_reason = 'post-switch step failed'
        return _pipeline_switch_rollback(run)
    if step == 'cleanup':
        run.res['error'] = message
        run.res['tail'] = row.get('tail') or deploy_integrate_shared_tail(message)
        return False
    run.res['error'] = message
    return False


def _pipeline_switch_rollback(run):
    """Call the rollback step and append its row in the shared deploy shape."""
    started = pipeline_switch_time.pipeline_switch_time_monotonic()
    try:
        detail = pipeline_step_rollback(run)
    except PipelineStop as stop:
        deploy_integrate_shared_row(
            run.res, 'rollback', started, 'failed', str(stop),
            reason=stop.reason or '', error=str(stop), tail=stop.tail)
    else:
        deploy_integrate_shared_row(
            run.res, 'rollback', started, 'ok', str(detail), reason='rolled_back')
        restore_row = getattr(run, 'rollback_restore_row', None)
        if restore_row:
            run.res['steps'].append(restore_row)
    return False
