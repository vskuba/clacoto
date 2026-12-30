"""Prepare the release list and decide whether the steps must run, skip or end early.

Search: release list step, resume after switch, pinned library skip, dry-run unit plan.
Documentation: pipeline
"""
import ast
from clacoto.pipeline_ import pipeline_switch_time
from pathlib import Path
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_RELEASE_DIR,
    _ship_check_ranges,
    _ship_pinned_consumer_conflicts,
    _ship_pinned_library_line,
    _ship_read_release,
)
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def pipeline_step_manifest(run) -> str:
    """Write the release list and set the skip/reason decisions for the other steps.

    Search: release list step, resume after switch, pinned library skip, dry-run unit plan.
    """
    return _ship_list_step(run)


def _ship_list_step(run):
    """Prepare the release; return the list line or raise the decision of this state."""
    started = pipeline_switch_time.pipeline_switch_time_monotonic()
    if getattr(run, 'joint_record', None):
        from clacoto.deploy_.deploy_ship_joint import (  # noqa: PLC0415
            deploy_ship_joint_release_prepare)
        prepared = deploy_ship_joint_release_prepare(
            run.data_dir, run.joint_record, run.claude_home)
        if prepared.get('merged'):
            run.roots = list(prepared.get('range_roots') or [])
    else:
        prepared = deploy_ship_release._ship_release_prepare(
            run.data_dir, run.main, run.head or run.res.get('head', ''), run.claude_home,
            run.update)
    if not prepared['merged']:
        message = 'no packages in the release list and no repository to update'
        run.res['error'] = message
        raise PipelineStop(message, reason='release_empty')
    if _ship_pinned_library_skip(run, prepared):
        run.pinned_library = True
        raise PipelineStop('library pinned by an installed consumer', reason='pinned_library')
    payload = prepared['payload']
    stamp = prepared['stamp']
    res = run.res
    if run.dry_run:
        res['release'] = {'stamp': stamp, 'path': str(prepared['release_path']),
                          'result': payload.get('result', ''), 'state': prepared['state'],
                          'packages': prepared['merged']}
        if prepared.get('locked_error'):
            res['error'] = str(prepared.get('locked_error'))
            raise PipelineStop(str(prepared.get('locked_error')), reason='locked_conflict')
        res['release'].setdefault('result', payload.get('result') or 'planned')
        res['commands'].append(f'# write release list {prepared["release_path"]}')
        service_roots = list(run.roots or [])
        service_roots.extend(str(one) for one in (prepared.get('roots') or {}).values())
        _ship_dry_run_prepare(run, prepared, service_roots)
        raise PipelineSkip('dry-run', f'{stamp} -> {prepared["release_path"]}')
    return _ship_list_flow(run, prepared, started)


def _ship_dry_run_prepare(run, prepared, service_roots):
    """Set the dry-run payload, range error, unit plan and dry-run skip rows."""
    payload = prepared['payload']
    run.payload = payload
    run.stamp = prepared['stamp']
    run.state = prepared['state']
    run.previous_stamp = prepared['previous_stamp']
    run.service_roots = service_roots
    run.head = ''
    range_error = _ship_check_ranges(run.roots, payload.get('packages') or [])
    run.range_error = range_error
    if not range_error:
        run.skip_steps['build'] = (
            'dry-run',
            f'build release environment beside current: {payload["stamp"]}')
    run.skip_steps['check'] = ('dry-run', f'check new environment for {payload["stamp"]}')
    run.skip_steps['switch'] = ('dry-run', f'current -> {payload["stamp"]}')
    if range_error:
        # Nothing after the error: no unit plan, no `next`, as the old dry run returned here.
        return
    plan, plan_error = _ship_dry_run_unit_plan(
        payload, service_roots or list(run.roots or []), run.data_dir, run.main)
    if plan:
        run.res['commands'].append(
            '# service units: write ' + (', '.join(plan['write']) or 'none') +
            '; replace ' + (', '.join(plan['replace']) or 'none') +
            '; remove ' + (', '.join(plan['remove']) or 'none') +
            '; restart ' + (', '.join(plan['restart']) or 'none'))
        if plan.get('next'):
            run.res['next'] = '; '.join(plan['next'])
    if plan_error:
        run.res['commands'].append(f'# service records unreadable: {plan_error}')


def _ship_list_flow(run, prepared, started):
    """Set the release state and skip rows for live, resume or a fresh release."""
    payload, stamp = prepared['payload'], prepared['stamp']
    release_path, existing = prepared['release_path'], prepared['existing']
    previous_stamp, state = prepared['previous_stamp'], prepared['state']
    merged = prepared['merged']
    res = run.res
    run.payload = payload
    run.stamp = stamp
    run.previous_stamp = previous_stamp
    run.state = state
    run.existing = existing
    run.release_path = release_path
    res['release'] = {'stamp': stamp, 'path': str(release_path),
                      'result': payload.get('result', ''), 'state': state, 'packages': merged}
    if state == 'live':
        for step in ('build', 'check', 'switch'):
            run.skip_steps[step] = ('already_live', f'release {stamp} is already live')
        for step in ('restart', 'live_check', 'publish'):
            run.skip_steps[step] = ('already_done', 'already done for this release')
        raise PipelineSkip('already_live', f'release {stamp} is already live')
    if state == 'after_switch':
        detail = f'current already points at {stamp}; continue after the switch'
        for step in ('build', 'check', 'switch'):
            run.skip_steps[step] = ('resume_after_switch', detail)
        progress = payload.get('after_switch')
        for step in ('restart', 'live_check', 'publish'):
            if isinstance(progress, dict) and progress.get(step) is True:
                run.skip_steps[step] = ('already_done', 'already done for this release')
        raise PipelineSkip('resume_after_switch', detail)
    if state == 'from_start' and payload.get('result') in ('failed', 'rolled_back', 'live',
                                                            'checked'):
        payload = deploy_ship_release._ship_release_reset(payload)
        run.payload = payload
    dropped = [str(one) for one in prepared.get('dropped') or [] if one]
    dropped_note = f'; dropped from the list: {", ".join(dropped)}' if dropped else ''
    state_row = None
    if not existing or existing.get('stamp') != stamp or \
            payload.get('result') in ('failed', 'rolled_back'):
        deploy_ship_release._ship_release_mark(
            run.data_dir, payload, 'planned', '', write=True)
        state_row = True
        run.list_row_detail = f'{stamp} -> {release_path}{dropped_note}'
        res['release'].update(result='planned', path=str(release_path))
    for error, reason in ((_ship_check_ranges(run.roots, merged), 'range_excluded'),
                          (str(prepared.get('locked_error') or ''), 'locked_conflict')):
        if error:
            deploy_ship_release._ship_release_mark(run.data_dir, payload, 'failed', error)
            res['error'] = error
            res['release'].update(result='failed')
            raise PipelineStop(error, reason=reason)
    return f'{stamp} -> {release_path}{dropped_note}'


def _ship_pinned_library_skip(run, prepared):
    """End green when an installed consumer pins this library at another revision."""
    conflicts = _ship_pinned_consumer_conflicts(
        run.main, run.head, prepared.get('roots') or {}, prepared.get('merged') or [])
    if not conflicts:
        return False
    line = _ship_pinned_library_line(run.main, run.head, conflicts)
    run.res['next'] = line
    run.res['pinned_library'] = conflicts
    run.log.write(f'# library pinned by an installed consumer: {line}')
    return True


def _ship_dry_run_unit_plan(payload, roots, data_dir, main):
    """Name units a dry run would write, replace, remove and restart, read from package sources."""
    records = []
    errors = []
    seen = set()
    candidates = list(roots or [])
    if main:
        candidates.insert(0, Path(main))
    for root in candidates:
        root = Path(root)
        if not root.exists() or str(root) in seen:
            continue
        seen.add(str(root))
        files = list(root.glob('*/service_/service.py')) + list(root.glob('service_/service.py'))
        for path in sorted(set(files)):
            found, error = _ship_service_record_source(path)
            if error:
                errors.append(error)
                continue
            records.extend(found)
    write, replace, restart = [], [], []
    previous = []
    previous_stamp = str(payload.get('previous') or '')
    if not previous_stamp:
        previous_stamp = deploy_ship_release._ship_previous_live_stamp(
            data_dir, str(payload.get('stamp') or ''))
    if previous_stamp:
        previous_payload = _ship_read_release(
            Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json')
        stored = previous_payload.get('services') if isinstance(previous_payload, dict) else None
        if isinstance(stored, dict):
            previous = [one for one in stored.get('records') or [] if isinstance(one, dict)]
    previous_by_name = {str(one.get('name') or ''): one for one in previous}
    new_units = set()
    for record in records:
        name = str(record.get('name') or '')
        if not name:
            continue
        service = f'{name}.service'
        timer = f'{name}.timer'
        new_units.add(service)
        if record.get('schedule'):
            new_units.add(timer)
        if service not in write:
            write.append(service)
        if record.get('schedule') and timer not in write:
            write.append(timer)
        for unit in record.get('replaces') or []:
            if unit not in replace:
                replace.append(unit)
        old = previous_by_name.get(name)
        if record.get('schedule'):
            changed_timer = old is None or old.get('schedule') != record.get('schedule') \
                or old.get('description') != record.get('description')
            if changed_timer and timer not in restart:
                restart.append(timer)
        elif record.get('may_restart', True) and service not in restart:
            restart.append(service)
    remove = []
    old_units = set()
    for record in previous:
        name = str(record.get('name') or '')
        if not name:
            continue
        old_units.add(f'{name}.service')
        if record.get('schedule'):
            old_units.add(f'{name}.timer')
    for unit in sorted(old_units - new_units - set(replace)):
        remove.append(unit)
    after = []
    for record in records:
        text = str(record.get('after_release') or '').strip()
        if text and text not in after:
            after.append(text)
    return {'write': write, 'replace': replace, 'remove': remove, 'restart': restart,
            'next': after}, '; '.join(errors)


def _ship_service_record_source(path):
    """Read ServiceRecord calls from one service_/service.py without importing it."""
    try:
        tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    except (OSError, SyntaxError) as bad:
        return None, str(bad)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else \
            func.attr if isinstance(func, ast.Attribute) else ''
        if name != 'ServiceRecord':
            continue
        fields = {}
        try:
            for keyword in node.keywords:
                if keyword.arg is None:
                    raise ValueError('**kwargs is not readable statically')
                fields[keyword.arg] = ast.literal_eval(keyword.value)
        except (ValueError, SyntaxError) as bad:
            return None, f'{path}: {bad}'
        found.append(fields)
    if not found:
        return None, f'{path}: no ServiceRecord declaration'
    return found, ''
