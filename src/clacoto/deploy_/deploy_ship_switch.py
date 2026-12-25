"""The release switch: build beside, check, switch, restart, live check, publish, rollback.

Search: build release environment, check new environment, switch current, release services,
rollback a release, publish plugin copies last.
Documentation: deploy_ship
Builds the release generation beside the active one with the real plugin-venv builder,
checks it (including that installed plugin copies' launchers answer from it), switches
`venvs/current`, restarts the declared services, verifies the live machine and only then
publishes the plugin copies, so a red live check rolls back before any copy moves.
"""
import ast
import json
import os
import re
import shlex
import time
from pathlib import Path
from clacoto_tools.config_.config_root import config_root_layer_checkout
from clacoto.deploy_.deploy_plugin import (deploy_plugin_identity, deploy_plugin_installed_info,
                                           deploy_plugin_registry_file)
from clacoto.deploy_.deploy_plugin_cache import deploy_plugin_cache_sweep
from clacoto.deploy_.deploy_profile import deploy_profile_env
from clacoto.deploy_ import deploy_service
from clacoto.deploy_ import deploy_service_apply
from clacoto.deploy_ import deploy_service_live
from clacoto.deploy_ import deploy_service_snapshot
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_integrate import (
    DEPLOY_SHARED_COMMAND_TIMEOUT,
    DEPLOY_SHARED_GIT_TIMEOUT,
    DEPLOY_SHARED_TAIL,
    DEPLOY_SHARED_TOOL_TIMEOUT,
    deploy_integrate_shared_env_for_python,
    deploy_integrate_shared_normalize_name,
    deploy_integrate_shared_spawn,
    deploy_integrate_shared_stop,
    deploy_integrate_shared_number,
    deploy_integrate_shared_row,
    deploy_integrate_shared_run,
    deploy_integrate_shared_tail,
)
from clacoto.deploy_.deploy_package_checks import deploy_package_checks_step
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_CURRENT_LINK,
    DEPLOY_SHIP_RELEASE_DIR,
    DEPLOY_SHIP_RELEASE_LOCK,
    DEPLOY_SHIP_VENVS_DIR,
    _ship_check_ranges,
    _ship_current_stamp,
    _ship_lock_release,
    _ship_package_roots,
    _ship_pinned_consumer_conflicts,
    _ship_pinned_library_line,
    _ship_read_release,
    _ship_registry_entries,
    _ship_release_lock_acquire,
    _ship_release_lock_still,
    _ship_release_mark,
    _ship_release_prepare,
    _ship_release_reset,
    _ship_release_state,
    _ship_write_release,
)

# Time limits, one place. The numbers are PROVISIONAL: the owner replaces them after the first
# real releases. A profile may tune each with the key named in DEPLOY_SHIP_TIMEOUT_KEYS.






def _ship_previous_live_stamp(data_dir, stamp):
    directory = Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR
    try:
        files = [one for one in directory.glob('*.json') if one.is_file()]
    except OSError:
        return ''
    files.sort(key=lambda one: one.stat().st_mtime, reverse=True)
    for path in files:
        got = _ship_read_release(path)
        if not got or got.get('stamp') == stamp:
            continue
        if str(got.get('result') or '') == 'live':
            return str(got.get('stamp') or path.stem)
    return ''


def _ship_after_mark(data_dir, payload, step):
    """Record one finished after-switch step on the release list, so a resume skips only it."""
    if not isinstance(payload, dict) or not payload.get('stamp'):
        return
    progress = payload.get('after_switch')
    if not isinstance(progress, dict):
        progress = {}
        payload['after_switch'] = progress
    if progress.get(step) is True:
        return
    progress[step] = True
    _ship_write_release(data_dir, payload)


def _ship_release_fail(res, log, step, started, message, reason='release_failed'):
    deploy_integrate_shared_row(res, step, started, 'failed', message, reason=reason, error=message)
    res['error'] = message
    return False
























































def _ship_after_switch(res, log, main, head, profile, data_dir, claude_home, dry_run=False,
                       skip_rows=(), payload=None):
    """Restart, live check, then publish last: a red live check rolls back before any copy moves.

    Returns 'ok', 'publish_failed' (the machine runs the new release, one copy is still old,
    `--resume` finishes only the publish) or 'failed' (the caller rolls back). Dry runs: True.
    """
    for step in ('restart', 'live_check', 'publish'):
        if step in skip_rows:
            deploy_integrate_shared_row(res, step, time.monotonic(), 'skipped',
                                        'already done for this release', reason='already_done')
    records = None
    if deploy_service._ship_stored_services(payload):
        try:
            records = deploy_service._ship_records(deploy_service._ship_stored_services(payload).get('records'))
        except (TypeError, ValueError):
            records = None
    if 'restart' not in skip_rows:
        row, records = _ship_restart_step(res, log, main, profile, data_dir, dry_run, payload)
        if row['result'] == 'failed':
            res['error'] = row.get('error') or row['detail']
            return 'failed'
        if not dry_run:
            _ship_after_mark(data_dir, payload, 'restart')
    else:
        if records is None:
            records, _error = deploy_service._ship_service_discover(
                deploy_ship_release._ship_current_python(data_dir), deploy_ship_release._ship_timeout(profile, 'service'), log)
    if dry_run:
        deploy_integrate_shared_row(res, 'live_check', time.monotonic(), 'skipped',
                                    'check the live environment and service health', reason='dry-run')
        row = _ship_publish_step(res, log, main, head, claude_home, dry_run, profile)
        if not res.get('next'):
            res['next'] = deploy_service_live._ship_after_release_next(records or [])
        return True
    if 'live_check' in skip_rows:
        pass
    else:
        started = time.monotonic()
        env_python = deploy_ship_release._ship_current_python(data_dir)
        error = deploy_service_live._ship_environment_probe(env_python, main, profile, post_switch=True)
        if not error:
            error = deploy_service_live._ship_service_live(
                records or [], payload or res.get('release') or {}, data_dir, profile, main, log)
        if isinstance(error, tuple):
            error, still = error
        else:
            still = []
        if error:
            res['error'] = error
            deploy_integrate_shared_row(res, 'live_check', started, 'failed', error,
                                        reason='live_check_red', error=error)
            return 'failed'
        detail = deploy_service_live._ship_check_detail(env_python, records or [])
        if still:
            detail += '; still old: ' + ', '.join(still)
        deploy_integrate_shared_row(res, 'live_check', started, 'ok', detail, reason='')
        _ship_after_mark(data_dir, payload, 'live_check')
    if 'publish' in skip_rows:
        res['next'] = deploy_service_live._ship_after_release_next(records or [])
        return 'ok'
    row = _ship_publish_step(res, log, main, head, claude_home, dry_run, profile)
    if row['result'] == 'failed':
        res['error'] = row.get('error') or row['detail']
        res['next'] = (f'cct deploy_.deploy_ship {main} --resume' if main
                       else 'cct deploy_.deploy_ship <repo> --resume')
        return 'publish_failed'
    _ship_after_mark(data_dir, payload, 'publish')
    res['next'] = deploy_service_live._ship_after_release_next(records or [])
    return 'ok'








def _ship_restart_step(res, log, main, profile, data_dir, dry_run, payload=None):
    started = time.monotonic()
    if dry_run:
        return deploy_integrate_shared_row(
            res, 'restart', started, 'skipped',
            'install changed service units and restart services with may_restart',
            reason='dry-run'), None
    records, error = deploy_service_apply._ship_service_apply(res, log, main, profile, data_dir, payload)
    if error:
        reason = ('service_records_failed' if error.startswith(('service record', 'no environment'))
                  else 'restart_timeout' if 'timed out' in error else 'restart_failed')
        return deploy_integrate_shared_row(
            res, 'restart', started, 'failed', error, reason=reason, error=error), records
    try:
        previous_records = deploy_service._ship_records(deploy_service._ship_stored_services(payload).get('previous_records'))
    except (TypeError, ValueError):
        previous_records = []
    replaced, removed = deploy_service._ship_units_leaving(records, previous_records)
    if not records and not removed:
        return deploy_integrate_shared_row(
            res, 'restart', started, 'skipped',
            'no services declared by the packages', reason='not_declared'), []
    still = [f'{record.name}.service' for record in records
             if not record.may_restart and not record.schedule]
    restartable = [record for record in records if record.may_restart and not record.schedule]
    timers = [record for record in records if record.schedule]
    detail = f'{len(restartable)} service(s) restarted'
    if timers:
        detail += f'; {len(timers)} timer(s) managed'
    if replaced:
        detail += f'; replaced: {", ".join(replaced)}'
    if removed:
        detail += f'; removed: {", ".join(removed)}'
    if still:
        detail += f'; still old (may not restart): {", ".join(still)}'
    return deploy_integrate_shared_row(res, 'restart', started, 'ok', detail, reason=''), records


def _ship_plugin_state(main, claude_home=None):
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


def _ship_release_event(main, action, payload, previous, result, steps=()):
    """One `deploy.release` row per package of a finished ship action: switch or rollback.

    Search: journal deploy release event, switch rollback release row.

    `previous` is the previous release payload (or None); version_from is the same package
    there, '' when there is no previous release. A payload without packages writes nothing.
    `steps` are the step rows of this run: their seconds stand in every row as one sum; the landing
    has a record of its own.
    """
    from clacoto.clacoto.clacoto_journal import clacoto_journal_append
    previous_packages = {str(one.get('name') or ''): str(one.get('version') or '')
                         for one in ((previous or {}).get('packages') or [])
                         if isinstance(one, dict)}
    seconds = round(sum(float(one.get('sec') or 0) for one in steps if one.get('step') != 'integrate'), 2)
    for one in payload.get('packages') or []:
        if not isinstance(one, dict) or not one.get('name'):
            continue
        clacoto_journal_append('deploy.release', {
            'repo': Path(main).name if main else '', 'action': action,
            'package': str(one['name']),
            'version_from': previous_packages.get(str(one['name']), ''),
            'version_to': str(one.get('version') or ''), 'result': result,
            **({'seconds': seconds} if seconds else {})},
            cwd=str(main) if main else '')


def _ship_release_rollback(res, log, main, data_dir, payload, claude_home, previous, reason,
                           profile=None):
    started = time.monotonic()
    if not previous:
        message = f'rollback impossible: there is no previous release ({reason})'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(res, 'rollback', started, 'failed', message,
                                    reason='rollback_unavailable', error=message)
        res['error'] = message
        return False
    try:
        switched = deploy_ship_release.claude_plugin_venv_release_switch(str(data_dir), previous)
    except Exception as bad:                         # noqa: BLE001 — rollback switch failure is a row
        switched = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(switched, dict):
        switched = {'ok': bool(switched)}
    if switched.get('ok') is not True:
        message = f'rollback switch to {previous} failed: {switched.get("error") or reason}'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(res, 'rollback', started, 'failed', message,
                                    reason='rollback_failed', error=message)
        res['error'] = message
        return False
    restore_error = deploy_service_snapshot._ship_service_restore_snapshot(
        res, log, main, data_dir, payload, profile or {})
    note = _ship_plugin_rollback_note(main, claude_home, previous)
    rolled_back = f'rolled back to {previous}: {reason}'
    if note:
        rolled_back += f'; {note}'
    message = rolled_back
    if restore_error:
        message += f'; after rollback: {restore_error}'
    _ship_release_mark(data_dir, payload, 'rolled_back', message)
    res['release'].update(result='rolled_back')
    _ship_release_event(main, 'rollback', payload,
                        _ship_read_release(Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR
                                           / f'{previous}.json'), 'rolled_back')
    deploy_integrate_shared_row(res, 'rollback', started, 'ok', rolled_back, reason='rolled_back')
    if restore_error:
        deploy_integrate_shared_row(res, 'rollback_restore', started, 'failed',
                                    f'after rollback: {restore_error}',
                                    reason='rollback_restore_failed',
                                    error=restore_error, tail=restore_error)
    res['error'] = message
    return False


def _ship_release_dry_run(res, log, main, profile, data_dir, claude_home, payload, roots,
                          release_path, target_rows, update, service_roots=None):
    res['release'].setdefault('result', payload.get('result') or 'planned')
    res['commands'].append(f'# write release list {release_path}')
    deploy_integrate_shared_row(res, 'release_list', time.monotonic(), 'skipped',
                                f'{payload["stamp"]} -> {release_path}', reason='dry-run')
    range_error = _ship_check_ranges(roots, payload.get('packages') or [])
    if range_error:
        deploy_integrate_shared_row(res, 'build', time.monotonic(), 'failed', range_error,
                                    reason='range_excluded', error=range_error)
        res['error'] = range_error
        return False
    deploy_integrate_shared_row(
        res, 'build', time.monotonic(), 'skipped',
        f'build release environment beside current: {payload["stamp"]}', reason='dry-run')
    deploy_integrate_shared_row(
        res, 'check', time.monotonic(), 'skipped',
        f'check new environment for {payload["stamp"]}', reason='dry-run')
    deploy_integrate_shared_row(
        res, 'switch', time.monotonic(), 'skipped', f'current -> {payload["stamp"]}',
        reason='dry-run')
    plan, plan_error = _ship_dry_run_unit_plan(payload, service_roots or list(roots or []),
                                               data_dir, main)
    if plan:
        res['commands'].append(
            '# service units: write ' + (', '.join(plan['write']) or 'none') +
            '; replace ' + (', '.join(plan['replace']) or 'none') +
            '; remove ' + (', '.join(plan['remove']) or 'none') +
            '; restart ' + (', '.join(plan['restart']) or 'none'))
        if plan.get('next'):
            res['next'] = '; '.join(plan['next'])
    if plan_error:
        res['commands'].append(f'# service records unreadable: {plan_error}')
    return _ship_after_switch(res, log, main, '', profile, data_dir, claude_home,
                              dry_run=True, payload=payload)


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
        previous_stamp = _ship_previous_live_stamp(data_dir, str(payload.get('stamp') or ''))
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


def _ship_publish_fail(res, started, message, reason):
    return deploy_integrate_shared_row(res, 'publish', started, 'failed', message,
                                       reason=reason, error=message)


def _ship_publish_step(res, log, main, head, claude_home, dry_run, profile=None):
    started = time.monotonic()
    if not main:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            'no repository: the package copies were updated by the caller', reason='no_repo')
    identity = deploy_plugin_identity(main)
    if not identity['plugin_repo']:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            'not a plugin repo (no .claude-plugin/plugin.json)', reason='not_plugin')
    key = identity['key']
    info = deploy_plugin_installed_info(main, claude_home)
    if not info['installed']:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            info['error'] or f'{key} is not installed under {info["home"]}', reason='not_installed')
    target = info['commit']
    if target and target == head:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            f'{key} installed at {head[:12]}', reason='already_installed')
    if not target and info['version'] and info['version'] == identity['version']:
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            f'{key} installed at version {info["version"]}', reason='already_installed')
    commands = [['claude', 'plugin', 'marketplace', 'update', identity['marketplace']],
                ['claude', 'plugin', 'update', key]]
    if dry_run:
        for argv in commands:
            res['commands'].append(shlex.join(argv))
        return deploy_integrate_shared_row(
            res, 'publish', started, 'skipped',
            '; '.join(shlex.join(one) for one in commands), reason='dry-run')
    env = dict(os.environ)
    for argv in commands:
        done = deploy_integrate_shared_run(
            argv, cwd=main, env=env, log=log, timeout=deploy_ship_release._ship_timeout(profile or {}, 'publish'))
        if done['timeout']:
            return _ship_publish_fail(
                res, started, f'{key}: {shlex.join(argv)}: '
                f'{deploy_integrate_shared_tail(done["out"], 1)}', 'publish_timeout')
        if done['rc'] != 0:
            what = 'marketplace update' if argv[2] == 'marketplace' else 'plugin update'
            return deploy_integrate_shared_row(
                res, 'publish', started, 'failed',
                f'{key}: claude plugin {what} failed (rc {done["rc"]}): '
                f'{deploy_integrate_shared_tail(done["out"], 1)}',
                reason='plugin_update_failed', error=f'{key}: claude plugin {what} failed',
                tail=deploy_integrate_shared_tail(done['out']))
    after = deploy_plugin_installed_info(main, claude_home)
    if not after['installed']:
        return _ship_publish_fail(
            res, started, f'{key} is not installed after the update', 'plugin_verify_failed')
    if after['commit']:
        if after['commit'] != head:
            return _ship_publish_fail(
                res, started, f'{key} installed commit {after["commit"][:12]} != local default '
                f'{head[:12]} after update', 'plugin_stale')
        detail = f'{key} installed at commit {after["commit"][:12]}'
    elif after['version']:
        if identity['version'] and after['version'] != identity['version']:
            return _ship_publish_fail(
                res, started, f'{key} installed version {after["version"]} != manifest '
                f'{identity["version"]} after update', 'plugin_stale')
        detail = f'{key} installed at version {after["version"]}'
    else:
        return _ship_publish_fail(
            res, started, f'{key} installed entry reports neither a commit nor a version',
            'plugin_verify_failed')
    report = deploy_plugin_cache_sweep(claude_home=after['home'], apply=False)
    if report.get('dropped'):
        detail += (f'; plugin cache has {len(report["dropped"])} old version(s) — '
                   'move them to the trash by hand: cct deploy_.deploy_plugin_cache --apply')
    return deploy_integrate_shared_row(res, 'publish', started, 'ok', detail, reason='')


def _ship_cleanup_generations(data_dir, payload, log, res=None):
    started = time.monotonic()
    try:
        report = deploy_ship_release.claude_plugin_venv_release_cleanup(
            str(data_dir), previous=str(payload.get('previous') or ''))
    except Exception as bad:                         # noqa: BLE001 — cleanup never turns a green release red
        report = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if report.get('ok') is not True:
        message = f'skipped: {report.get("error") or "unknown"}'
        log.write(f'# release cleanup {message}')
        if res is not None:
            deploy_integrate_shared_row(
                res, 'cleanup', started, 'skipped', message, reason='cleanup_skipped')
        return report
    old = list(report.get('old') or [])
    sizes = report.get('sizes') if isinstance(report.get('sizes'), dict) else {}
    names = ', '.join(f'{name} ({sizes.get(name, 0)} bytes)' for name in old)
    line = str(report.get('line') or '')
    log.write('# release cleanup kept: ' + ', '.join(report.get('kept') or []))
    if old:
        log.write('# release cleanup old: ' + names)
        if line:
            log.write('# release cleanup: ' + line)
    else:
        log.write('# release cleanup: no old plugin environments')
    if res is not None:
        detail = (f'old: {names}; {line}' if old else 'no old plugin environments')
        deploy_integrate_shared_row(res, 'cleanup', started, 'ok', detail, reason='')
    return report


def _ship_release_flow(res, log, main, head, profile, data_dir, claude_home, update, dry_run):
    started = time.monotonic()
    roots = _ship_package_roots(main) if main else []
    try:
        if dry_run:
            return _ship_flow_dry(res, log, main, profile, data_dir, claude_home, update, roots)
        lock_handle, lock_path = _ship_release_lock_acquire(data_dir, main, res)
        if lock_handle is None:
            deploy_integrate_shared_row(
                res, 'lock', started, 'failed',
                f'another release is running: {lock_path}', reason='release_locked',
                error=str(lock_path))
            res['error'] = f'another release is running: {lock_path}'
            return False
        res['lock'] = str(lock_path)
        try:
            return _ship_flow_locked(
                res, log, main, head, profile, data_dir, claude_home, update, roots,
                lock_handle=lock_handle)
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


def _ship_pinned_library_skip(res, log, main, head, prepared):
    """End green when an installed consumer pins this library at another revision.

    The library itself is already pushed and checked; building or switching the shared
    environment now would leave that consumer on a library it was not built for. The
    consumer's own release takes the library revision it pins.
    """
    conflicts = _ship_pinned_consumer_conflicts(
        main, head, prepared.get('roots') or {}, prepared.get('merged') or [])
    if not conflicts:
        return False
    line = _ship_pinned_library_line(main, head, conflicts)
    res['next'] = line
    res['pinned_library'] = conflicts
    log.write(f'# library pinned by an installed consumer: {line}')
    return True


def _ship_flow_dry(res, log, main, profile, data_dir, claude_home, update, roots):
    started = time.monotonic()
    prepared = _ship_release_prepare(data_dir, main, res.get('head', ''), claude_home, update)
    if not prepared['merged']:
        return _ship_release_fail(
            res, log, 'release_list', started,
            'no packages in the release list and no repository to update', reason='release_empty')
    if _ship_pinned_library_skip(res, log, main, res.get('head', ''), prepared):
        return True
    payload = prepared['payload']
    res['release'] = {'stamp': prepared['stamp'], 'path': str(prepared['release_path']),
                      'result': payload.get('result', ''), 'state': prepared['state'],
                      'packages': prepared['merged']}
    if prepared.get('locked_error'):
        return _ship_release_fail(res, log, 'release_list', started,
                                  prepared['locked_error'], reason='locked_conflict')
    service_roots = list(roots or [])
    service_roots.extend(str(one) for one in (prepared.get('roots') or {}).values())
    return _ship_release_dry_run(
        res, log, main, profile, data_dir, claude_home, payload, roots,
        prepared['release_path'], prepared['target_rows'], update, service_roots)


def _ship_flow_locked(res, log, main, head, profile, data_dir, claude_home, update, roots,
                      lock_handle=None):
    started = time.monotonic()
    prepared = _ship_release_prepare(data_dir, main, head, claude_home, update)
    if not prepared['merged']:
        return _ship_release_fail(
            res, log, 'release_list', started,
            'no packages in the release list and no repository to update', reason='release_empty')
    if _ship_pinned_library_skip(res, log, main, head, prepared):
        return True
    payload, stamp = prepared['payload'], prepared['stamp']
    release_path, existing = prepared['release_path'], prepared['existing']
    previous_stamp, state = prepared['previous_stamp'], prepared['state']
    merged = prepared['merged']
    res['release'] = {'stamp': stamp, 'path': str(release_path),
                      'result': payload.get('result', ''), 'state': state, 'packages': merged}
    if state == 'live':
        for step in ('release_list', 'build', 'check', 'switch'):
            deploy_integrate_shared_row(res, step, time.monotonic(), 'skipped',
                                        f'release {stamp} is already live', reason='already_live')
        _ship_after_switch(
            res, log, main, head, profile, data_dir, claude_home,
            dry_run=False, skip_rows=('publish', 'restart', 'live_check'), payload=payload)
        _ship_cleanup_generations(data_dir, payload, log, res)
        return True
    if state == 'after_switch':
        for step in ('release_list', 'build', 'check', 'switch'):
            deploy_integrate_shared_row(
                res, step, time.monotonic(), 'skipped',
                f'current already points at {stamp}; continue after the switch',
                reason='resume_after_switch')
        progress = payload.get('after_switch')
        skip = tuple(step for step in ('restart', 'live_check', 'publish')
                     if isinstance(progress, dict) and progress.get(step) is True)
        outcome = _ship_after_switch(res, log, main, head, profile, data_dir, claude_home,
                                     dry_run=False, skip_rows=skip, payload=payload)
        if outcome == 'ok':
            _ship_release_mark(data_dir, payload, 'live', '')
            res['release'].update(result='live')
            _ship_cleanup_generations(data_dir, payload, log, res)
            return True
        if outcome == 'publish_failed':
            res['release'].update(result='checked')
            return False
        rollback_stamp = (str(payload.get('previous') or '') or
                          _ship_previous_live_stamp(data_dir, stamp))
        _ship_release_rollback(
            res, log, main, data_dir, payload, claude_home,
            rollback_stamp, 'post-switch step failed', profile)
        return False
    if state == 'from_start' and payload.get('result') in ('failed', 'rolled_back', 'live',
                                                            'checked'):
        payload = _ship_release_reset(payload)
    dropped = [str(one) for one in prepared.get('dropped') or [] if one]
    dropped_note = f'; dropped from the list: {", ".join(dropped)}' if dropped else ''
    state_row = None
    if not existing or existing.get('stamp') != stamp or \
            payload.get('result') in ('failed', 'rolled_back'):
        _ship_release_mark(data_dir, payload, 'planned', '', write=True)
        state_row = deploy_integrate_shared_row(
            res, 'release_list', started, 'ok',
            f'{stamp} -> {release_path}{dropped_note}', reason='')
        res['release'].update(result='planned', path=str(release_path))
    for error, reason in ((_ship_check_ranges(roots, merged), 'range_excluded'),
                          (str(prepared.get('locked_error') or ''), 'locked_conflict')):
        if error:
            _ship_release_mark(data_dir, payload, 'failed', error)
            if state_row is not None:
                state_row.update(result='failed', detail=error, reason=reason, error=error)
            else:
                deploy_integrate_shared_row(
                    res, 'release_list', started, 'failed', error, reason=reason, error=error)
            res['error'] = error
            res['release'].update(result='failed')
            return False
    if state_row is None:
        deploy_integrate_shared_row(
            res, 'release_list', started, 'ok',
            f'{stamp} -> {release_path}{dropped_note}', reason='')
    build = _ship_build_step(res, log, main, data_dir, payload, stamp, profile)
    if build is None:
        return False
    env_python = str(build.get('python') or '')
    checked = _ship_check_step(res, log, main, profile, data_dir, payload, env_python,
                               claude_home=claude_home)
    if not checked:
        return False
    if not _ship_switch_step(
            res, log, main, head, data_dir, payload, stamp, profile, claude_home,
            previous_stamp, lock_handle=lock_handle):
        return False
    return True


def _ship_build_step(res, log, main, data_dir, payload, stamp, profile):
    started = time.monotonic()
    if main:
        log.write(f'# build release {stamp}')
    timeout = deploy_ship_release._ship_timeout(profile, 'build')
    try:
        build = deploy_ship_release.claude_plugin_venv_release_build(str(data_dir), payload, timeout=timeout)
    except Exception as bad:                         # noqa: BLE001 — builder failure is a row
        build = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(build, dict):
        build = {'ok': False, 'error': f'builder returned {type(build).__name__}'}
    if build.get('ok') is not True:
        message = build.get('error') or 'release environment build failed'
        if time.monotonic() - started > timeout:
            message = f'build timed out after {timeout:g} s: {message}'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(
            res, 'build', started, 'failed', message, reason='build_failed',
            error=message, tail=str(build.get('log') or message))
        res['error'] = message
        res['release'].update(result='failed')
        return None
    build_sec = time.monotonic() - started
    if build_sec > timeout:
        message = f'build timed out after {timeout:g} s (builder returned after {build_sec:.1f} s)'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(
            res, 'build', started, 'failed', message, reason='build_timeout', error=message)
        res['error'] = message
        res['release'].update(result='failed')
        return None
    _ship_release_mark(data_dir, payload, 'built', '')
    deploy_integrate_shared_row(
        res, 'build', started, 'ok',
        str(build.get('detail') or build.get('path') or build.get('target') or f'built {stamp}'),
        reason='')
    return build


def _ship_dropin_check(records):
    """'' when no drop-in of our units sets an ExecStart; an error naming the file or ''.

    A `<unit>.service.d/*.conf` overrides the unit file the record renders: the release
    would restart a different command than the record declares. The check runs before the
    switch, while the machine is still wholly old; the restart re-reads the effective
    ExecStart from systemd and catches a drop-in that appears in between.
    """
    unit_dir = deploy_service._ship_unit_dir()
    for record in records:
        drop_dir = unit_dir / f'{record.name}.service.d'
        try:
            confs = sorted(drop_dir.glob('*.conf'))
        except OSError:
            continue
        for conf in confs:
            try:
                lines = conf.read_text(encoding='utf-8').splitlines()
            except OSError:
                continue
            for line in lines:
                if line.strip().startswith('ExecStart='):
                    return (f'drop-in {conf} sets ExecStart for {record.name}.service; '
                            'the record renders the unit without it; next: remove the '
                            'drop-in, or render its command into the record, then re-run '
                            'the release')
    return ''


def _ship_check_step(res, log, main, profile, data_dir, payload, env_python,
                     claude_home=None):
    started = time.monotonic()
    error, records = deploy_service_live._ship_check_environment(env_python, payload, profile, main, log)
    if not error:
        error = deploy_service_live._ship_installed_launcher_check(env_python, claude_home, profile, log)
    if not error:
        error = _ship_dropin_check(records)
    package_result = {'error': '', 'checks': [], 'data': [], 'no_baseline': [], 'sec': 0.0}
    if not error:
        old_python = deploy_ship_release._ship_current_python(data_dir)
        if not Path(old_python).is_file():
            old_python = ''
        package_result = deploy_package_checks_step(
            env_python, old_python, main, deploy_ship_release._ship_timeout(profile, 'check'), log)
        error = package_result.get('error') or ''
    if error:
        _ship_release_mark(data_dir, payload, 'failed', error)
        deploy_integrate_shared_row(res, 'check', started, 'failed', error,
                                    reason='check_failed', error=error)
        res['error'] = error
        res['release'].update(result='failed')
        return False
    # A snapshot is taken in every run that has not switched yet: a run killed after the
    # check and a unit edited by hand in between must not roll back to the older day.
    previous_stamp = _ship_current_stamp(data_dir)
    previous_records = []
    if previous_stamp:
        previous = _ship_read_release(
            Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json')
        prev_services = previous.get('services') if isinstance(previous, dict) else None
        if isinstance(prev_services, dict):
            previous_records = [one for one in prev_services.get('records') or []
                                if isinstance(one, dict)]
    units = []
    for record in records:
        units.extend([f'{record.name}.service', f'{record.name}.timer'])
    for one in previous_records:
        name = str(one.get('name') or '')
        if name:
            units.extend([f'{name}.service', f'{name}.timer'])
    for record in records:
        units.extend(record.replaces)
    snapshot, snapshot_error = deploy_service_snapshot._ship_service_snapshot(
        units, main, log, deploy_ship_release._ship_timeout(profile, 'service'),
        masked_units={f'{record.name}.service' for record in records}
        | {f'{record.name}.timer' for record in records if record.schedule})
    if snapshot_error:
        _ship_release_mark(data_dir, payload, 'failed', snapshot_error)
        deploy_integrate_shared_row(
            res, 'check', started, 'failed', snapshot_error,
            reason='check_failed', error=snapshot_error)
        res['error'] = snapshot_error
        res['release'].update(result='failed')
        return False
    payload['services'] = {
        'records': [deploy_service._ship_record_payload(record) for record in records],
        'previous_records': previous_records,
        'snapshot': snapshot,
    }
    _ship_release_mark(data_dir, payload, 'checked', '')
    deploy_integrate_shared_row(res, 'check', started, 'ok',
                                deploy_service_live._ship_check_detail(env_python, records, package_result), reason='')
    return True


def _ship_switch_step(res, log, main, head, data_dir, payload, stamp, profile, claude_home,
                      previous_stamp, lock_handle=None):
    started = time.monotonic()
    if previous_stamp and (Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json').is_file() \
            and not (Path(data_dir) / DEPLOY_SHIP_VENVS_DIR / previous_stamp).is_dir():
        message = (f'previous generation {previous_stamp} is missing, so a rollback would '
                   f'have nothing to return to; the machine is still on {previous_stamp}; '
                   f'next: restore the generation, then run the release again')
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(res, 'switch', started, 'failed', message,
                                    reason='previous_missing', error=message)
        res['error'] = message
        res['release'].update(result='failed')
        return False
    lock_error = _ship_release_lock_still(
        lock_handle, Path(data_dir) / DEPLOY_SHIP_RELEASE_LOCK)
    if lock_error:
        _ship_release_mark(data_dir, payload, 'failed', lock_error)
        deploy_integrate_shared_row(res, 'switch', started, 'failed', lock_error,
                                    reason='lock_replaced', error=lock_error)
        res['error'] = lock_error
        res['release'].update(result='failed')
        return False
    # `previous` is written before the link moves, and is never the own stamp: a switch
    # that returns late still moved `current`, and the next run must know where back is.
    try:
        previous_before = _ship_current_stamp(data_dir)
    except RuntimeError:
        previous_before = ''
    if previous_before == stamp:
        previous_before = str(payload.get('previous') or '') if \
            payload.get('previous') != stamp else ''
    if previous_before:
        payload['previous'] = previous_before
        _ship_write_release(data_dir, payload)
    try:
        switch = deploy_ship_release.claude_plugin_venv_release_switch(str(data_dir), stamp)
    except Exception as bad:                         # noqa: BLE001 — switch failure is a row
        switch = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(switch, dict):
        switch = {'ok': bool(switch)}
    if switch.get('ok') is not True:
        message = switch.get('error') or 'current switch failed'
        _ship_release_mark(data_dir, payload, 'failed', message)
        deploy_integrate_shared_row(res, 'switch', started, 'failed', message,
                                    reason='switch_failed', error=message)
        res['error'] = message
        res['release'].update(result='failed')
        return False
    switch_previous = switch.get('previous') or previous_before or previous_stamp
    if switch_previous == stamp:
        switch_previous = previous_before
    payload['previous'] = switch_previous
    _ship_write_release(data_dir, payload)
    if time.monotonic() - started > deploy_ship_release._ship_timeout(profile, 'switch'):
        # The link already moved, so the slowness is an after-switch failure: go through
        # the rollback instead of leaving `current` on a release marked failed.
        message = f'switch timed out after {deploy_ship_release._ship_timeout(profile, "switch"):g} s'
        deploy_integrate_shared_row(res, 'switch', started, 'failed', message,
                                    reason='switch_timeout', error=message)
        _ship_release_event(main, 'switch', payload,
                            _ship_read_release(Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR
                                               / f'{switch_previous}.json') if switch_previous
                            else None, 'failed')
        _ship_release_rollback(
            res, log, main, data_dir, payload, claude_home,
            switch_previous, message, profile)
        return False
    deploy_integrate_shared_row(
        res, 'switch', started, 'ok',
        f'current -> {stamp} (previous {switch_previous or "none"})', reason='')
    res['release'].update(result='checked', previous=switch_previous)
    previous_payload = _ship_read_release(
        Path(data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{switch_previous}.json') \
        if switch_previous else None
    outcome = _ship_after_switch(res, log, main, head, profile, data_dir, claude_home,
                                 dry_run=False, payload=payload)
    if outcome == 'ok':
        _ship_release_mark(data_dir, payload, 'live', '')
        res['release'].update(result='live')
        _ship_release_event(main, 'switch', payload, previous_payload, 'live', res['steps'])
        _ship_cleanup_generations(data_dir, payload, log, res)
        return True
    if outcome == 'publish_failed':
        res['release'].update(result='checked', previous=switch_previous)
        _ship_release_event(main, 'switch', payload, previous_payload, 'checked')
        return False
    _ship_release_rollback(
        res, log, main, data_dir, payload, claude_home,
        switch_previous, 'post-switch step failed', profile)
    return False
