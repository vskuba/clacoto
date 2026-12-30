"""Push and release one prepared joint release: core, shared plugins, then one switch.

Search: joint release push, push several packages in one release, resume joint release,
publish plugins still old, create tags at joint release.
Documentation: deploy_ship

The check prepares both commits and writes its marks. This module accepts only that
prepared state, creates the release tags from the record, pushes the core first and the
shared repository second (each atomic with its tags), then runs the ordinary switch
pipeline once with the joint release list. A partial push or a partial publish is
finished by `--resume`; the record and the remotes say what already happened.
"""
import time
from pathlib import Path

from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_command import (
    DEPLOY_COMMAND_GIT_TIMEOUT,
    DeployCommandLog,
    deploy_command_row,
    deploy_command_run,
    deploy_command_tail,
)
from clacoto.deploy_.deploy_integrate import deploy_integrate_profile
from clacoto.deploy_.deploy_remote import deploy_remote_state
from clacoto.deploy_.deploy_ship_joint import (
    _joint_main,
    _profile_identity,
    deploy_ship_joint_record_read,
    deploy_ship_joint_record_write,
)
from clacoto.deploy_.deploy_ship_release import _ship_current_stamp, _ship_data_dir
from clacoto.deploy_.deploy_version import deploy_version_tag
from clacoto.pipeline_.pipeline_joint import _prepared_fault
from clacoto.pipeline_.pipeline_mark import pipeline_mark_read
from clacoto.pipeline_.pipeline_switch import pipeline_switch_run
from clacoto_tools.git_.git_command import git_command_ask, git_command_run


def deploy_ship_joint_release_run(core_repo, refs=(), with_specs=(), push=False, resume=False,
                          worktree_root='', data_dir='', claude_home=None) -> dict:
    """Push both prepared repositories and run one switch; resume finishes partial work.

    Search: joint release push, resume joint release, push several packages in one release.
    """
    main = _joint_main(core_repo)
    data = _ship_data_dir(data_dir, claude_home)
    record = deploy_ship_joint_record_read(data, main.name)
    if not record:
        res = _joint_release_res(main, data, {})
        return _fail(res, 'record', f'no prepared joint release for {main.name}; '
                     'run --check --with first', reason='not_prepared')
    res = _joint_release_res(main, data, record)
    core = record.get('core') or {}
    shared = record.get('shared') or {}
    res.update(default=core.get('default') or '', head=core.get('sha') or '',
               resume=bool(resume))
    fault = _spec_fault(record, refs, with_specs)
    if fault:
        return _fail(res, 'record', fault, reason='record_mismatch')
    fault = _acceptance_fault(record, data, resume)
    if fault:
        return _fail(res, 'check', fault, reason='not_checked')
    made, fault = _create_tags(record)
    if fault:
        return _fail(res, 'tags', fault, reason='tag_conflict')
    if made:
        deploy_command_row(res, 'tags', time.monotonic(), 'ok',
                           f'prepared tag(s): {", ".join(made)}')
    else:
        deploy_command_row(res, 'tags', time.monotonic(), 'skipped',
                           'all release tags already exist at the prepared commits',
                           reason='already_tagged')
    core_wt = Path(str(core.get('worktree') or ''))
    shared_wt = Path(str(shared.get('worktree') or ''))
    core_profile = deploy_integrate_profile(core_wt)
    tag_rows = _tag_rows(record)
    core_tags = [(tag, target) for label, _wt, tag, target, _identity in tag_rows
                 if label == 'core']
    shared_tags = [(tag, target) for label, _wt, tag, target, _identity in tag_rows
                   if label == 'shared']
    log = DeployCommandLog(None)
    if not _push_repo(res, log, 'core', main, core_wt, str(core.get('default') or ''),
                      str(core.get('base') or ''), str(core.get('sha') or ''),
                      core_tags, core_profile, resume, record, data):
        return res
    if not _push_repo(res, log, 'shared', Path(str(shared.get('repo') or '')),
                      shared_wt, str(shared.get('default') or ''),
                      str(shared.get('base') or ''), str(shared.get('sha') or ''),
                      shared_tags, core_profile, resume, record, data):
        return res
    started = time.monotonic()
    ok = pipeline_switch_run(res, log, main, str(core.get('sha') or ''), core_profile,
                             data, claude_home, False, False, joint_record=record)
    if not ok:
        if not res.get('error'):
            failed = [one for one in res.get('steps') or [] if one.get('result') == 'failed']
            res['error'] = str((failed[0] if failed else {}).get('error') or 'release failed')
        return res
    res['ok'] = True
    return res


def _joint_release_res(main, data, record) -> dict:
    return {
        'ok': False, 'repo': str(record.get('name') or (main.name if main else '')),
        'main': str(main or ''), 'default': '', 'head': '', 'remote': '',
        'steps': [], 'commands': [], 'error': '', 'tail': '', 'log': '',
        'next': '', 'pins': [], 'dry_run': False, 'resume': False, 'update': False,
        'lock': '', 'data_dir': str(data or ''), 'release': {},
    }


def _fail(res, step, message, reason='release_error', tail=''):
    row = {'step': step, 'result': 'failed', 'sec': 0.0, 'detail': message,
           'reason': reason, 'error': message}
    if tail:
        row['tail'] = tail
    res['steps'].append(row)
    res['error'] = message
    res['tail'] = tail or message
    return res


def _spec_fault(record, refs, with_specs) -> str:
    core = record.get('core') or {}
    shared = record.get('shared') or {}
    if refs:
        wanted = [str(one) for one in (refs if not isinstance(refs, str) else [refs])]
        if wanted != [str(one) for one in core.get('refs') or []]:
            return (f'the prepared record is for core refs {core.get("refs") or []}, '
                    f'not {wanted}; run --check again')
    if not with_specs:
        return ''
    from clacoto.deploy_.deploy_ship_joint import deploy_ship_joint_parse_specs  # noqa: PLC0415
    specs = deploy_ship_joint_parse_specs(with_specs)
    plugins = list(shared.get('plugins') or [])
    if len(specs) != len(plugins):
        return (f'the prepared record carries {len(plugins)} plugin(s), '
                f'but --with names {len(specs)}; run --check again')
    shared_repo = Path(str(shared.get('repo') or ''))
    for (folder, branch), one in zip(specs, plugins):
        want = (shared_repo / str(one.get('folder') or '')).resolve() if one.get('folder') \
            else shared_repo.resolve()
        got = Path(folder).resolve()
        if got != want:
            return (f'the prepared record has plugin {want}, not {got}; run --check again')
        if branch and branch != str(one.get('branch') or ''):
            return (f'the prepared record has branch {one.get("branch") or "(none)"} '
                    f'for {want.name}, not {branch}; run --check again')
    return ''


def _acceptance_fault(record, data, resume: bool) -> str:
    check = record.get('check') or {}
    if not check.get('ok'):
        return 'the joint state was not checked (run --check --with first)'
    core = record.get('core') or {}
    shared = record.get('shared') or {}
    fault = _prepared_fault(record)
    if fault:
        return fault
    marks = ((record.get('name') or '', core), (Path(str(shared.get('repo') or '')).name, shared))
    for name, one in marks:
        mark = pipeline_mark_read(data, name)
        if not mark:
            return f'the check mark of {name} is missing'
        prepared = mark.get('prepared') if isinstance(mark.get('prepared'), dict) else {}
        if mark.get('sha') != one.get('sha'):
            return f'the check mark of {name} names another prepared commit'
        if prepared.get('core', {}).get('sha') != core.get('sha') \
                or prepared.get('shared', {}).get('sha') != shared.get('sha'):
            return f'the check mark of {name} names another joint state'
    now = _ship_current_stamp(data)
    allowed = {str(check.get('live') or '')}
    if resume and check.get('stamp'):
        allowed.add(str(check.get('stamp')))
    if now not in allowed:
        return 'the live version changed after the check'
    for label, one, main in (('core', core, Path(str(core.get('repo') or ''))),
                             ('shared', shared, Path(str(shared.get('repo') or '')))):
        default = str(one.get('default') or '')
        name, _url, remote_sha, error = deploy_remote_state(
            main, default, log=DeployCommandLog(None))
        if error:
            return f'cannot read {label} origin/{default}: {error}'
        base = str(one.get('base') or '')
        sha = str(one.get('sha') or '')
        if remote_sha == base:
            continue
        if resume and remote_sha == sha:
            continue
        return (f'{label} origin/{default} is at {remote_sha[:12] or "(missing)"}, '
                f'not the prepared base {base[:12]}')
    return ''


def _tag_rows(record) -> list:
    """`(label, repo worktree, tag, target commit, identity)` for every release tag."""
    core = record.get('core') or {}
    shared = record.get('shared') or {}
    core_wt = Path(str(core.get('worktree') or ''))
    shared_wt = Path(str(shared.get('worktree') or ''))
    identity = _profile_identity(deploy_integrate_profile(core_wt))
    out = []
    for one in core.get('releases') or []:
        out.append(('core', core_wt, str(one.get('tag') or ''),
                    str(one.get('commit') or core.get('sha') or ''), identity))
    for plugin in shared.get('plugins') or []:
        for one in plugin.get('releases') or []:
            out.append(('shared', shared_wt, str(one.get('tag') or ''),
                        str(one.get('commit') or plugin.get('commit') or ''), identity))
    return [one for one in out if one[2] and one[3]]


def _create_tags(record) -> tuple:
    """Create missing local tags at the prepared commits; return `(tags, error)`."""
    rows = _tag_rows(record)
    for label, wt, tag, target, _identity in rows:
        got = git_command_ask(wt, 'rev-parse', '--verify', f'refs/tags/{tag}^{{commit}}')
        if got and got != target:
            return [], (f'{label} tag {tag} already exists at {got[:12]}, not {target[:12]} '
                        '— refusing to move or overwrite it')
    by_repo, made = {}, []
    for label, wt, tag, target, identity in rows:
        key = str(wt)
        by_repo.setdefault(key, {'wt': wt, 'identity': identity, 'releases': []})
        by_repo[key]['releases'].append({'tag': tag, 'commit': target})
    for key, group in by_repo.items():
        got = deploy_version_tag(group['wt'], group['releases'],
                                 identity=group['identity'])
        made.extend(one['tag'] for one in group['releases']
                    if git_command_ask(group['wt'], 'rev-parse', '--verify',
                                       f'refs/tags/{one["tag"]}^{{commit}}') == one['commit'])
        if got.get('error') and not got.get('error', '').startswith('tag '):
            return made, str(got['error'])
    for label, wt, tag, target, _identity in rows:
        got = git_command_ask(wt, 'rev-parse', '--verify', f'refs/tags/{tag}^{{commit}}')
        if got != target:
            return made, f'{label} tag {tag} is {got[:12] or "(missing)"}, not {target[:12]}'
    return made, ''


def _remote_tags(wt, remote_name, log):
    from clacoto.deploy_.deploy_ship import _ship_remote_tag_targets  # noqa: PLC0415
    return _ship_remote_tag_targets(wt, remote_name, log)


def _push_repo(res, log, label, main, wt, default, base, sha, tag_rows, profile,
               resume, record, data) -> bool:
    started = time.monotonic()
    step = f'push_{label}'
    remote_name, _url, remote_sha, error = deploy_remote_state(
        main, default, log=log)
    if error:
        deploy_command_row(res, step, started, 'failed',
                           f'cannot read the remote: {error}', reason='remote_unreadable',
                           error=f'cannot read the remote: {error}')
        res['error'] = f'cannot read the remote: {error}'
        return False
    targets, tag_error = _remote_tags(wt, remote_name, log)
    if tag_error:
        message = f'cannot read remote tags: {tag_error}'
        deploy_command_row(res, step, started, 'failed', message,
                           reason='tag_check_failed', error=message)
        res['error'] = message
        return False
    missing_tags, conflicts = [], []
    for tag, target in tag_rows:
        if tag not in targets:
            missing_tags.append((tag, target))
        elif targets[tag] != target:
            conflicts.append((tag, targets[tag], target))
    if conflicts:
        tag, got, want = conflicts[0]
        message = (f'remote tag {tag} already exists at {got[:12]}, not {want[:12]} '
                   '— refusing to move or overwrite it')
        deploy_command_row(res, step, started, 'failed', message,
                           reason='tag_conflict', error=message)
        res['error'] = message
        return False
    if remote_sha == sha:
        if missing_tags:
            push_ref = f'{sha}:refs/heads/{default}'
            tag_refs = [f'refs/tags/{tag}:refs/tags/{tag}' for tag, _target in missing_tags]
            argv = ['git', '-C', str(wt), 'push', '--atomic', remote_name, push_ref, *tag_refs]
            done = deploy_command_run(argv, cwd=wt, log=log,
                                      timeout=DEPLOY_COMMAND_GIT_TIMEOUT)
            if done['rc'] != 0:
                message = (f'git push failed (rc {done["rc"]}): '
                           f'{deploy_command_tail(done["out"], 1)}')
                deploy_command_row(res, step, started, 'failed', message,
                                   reason='push_failed', error=message,
                                   tail=deploy_command_tail(done['out']))
                res['error'] = message
                return False
        message = f'origin/{default} already at {sha[:12]}'
        if missing_tags:
            message += f'; pushed tag(s) {", ".join(tag for tag, _ in missing_tags)}'
        after = _ship_verify_remote(main, default, sha, wt, remote_name, tag_rows, log)
        if after:
            deploy_command_row(res, step, started, 'failed', after,
                               reason='push_verify_failed', error=after)
            res['error'] = after
            return False
        deploy_command_row(res, step, started, 'ok', message + ' (remote verified)')
        record.setdefault('push', {})[label] = sha
        deploy_ship_joint_record_write(data, record)
        return True
    if remote_sha != base:
        message = (f'remote {remote_name}/{default} at {remote_sha[:12] or "(missing)"} '
                   f'is not the prepared base {base[:12]} — refusing a non-fast-forward push')
        deploy_command_row(res, step, started, 'failed', message,
                           reason='diverged_remote', error=message)
        res['error'] = message
        return False
    from clacoto.deploy_.deploy_ship import _ship_push_checks  # noqa: PLC0415
    check_ok, check_reason, check_tail = _ship_push_checks(
        wt, profile, remote_sha, sha, log)
    if not check_ok:
        message = f'push check refused: {check_reason}'
        deploy_command_row(res, step, started, 'failed', message,
                           reason='push_gate_failed', error=message, tail=check_tail)
        res['error'] = message
        return False
    push_ref = f'{sha}:refs/heads/{default}'
    tag_refs = [f'refs/tags/{tag}:refs/tags/{tag}' for tag, _target in tag_rows
                if tag not in targets]
    argv = ['git', '-C', str(wt), 'push', '--atomic', remote_name, push_ref, *tag_refs]
    log.write(f'# push {remote_name} {push_ref} {", ".join(tag_refs)}: {sha[:12]}')
    done = deploy_command_run(argv, cwd=wt, log=log,
                              timeout=DEPLOY_COMMAND_GIT_TIMEOUT)
    if done['rc'] != 0:
        message = (f'git push failed (rc {done["rc"]}): '
                   f'{deploy_command_tail(done["out"], 1)}')
        deploy_command_row(res, step, started, 'failed', message,
                           reason='push_failed', error=message,
                           tail=deploy_command_tail(done['out']))
        res['error'] = message
        return False
    after_error = _ship_verify_remote(main, default, sha, wt, remote_name, tag_rows, log)
    if after_error:
        deploy_command_row(res, step, started, 'failed', after_error,
                           reason='push_verify_failed', error=after_error)
        res['error'] = after_error
        return False
    tags_note = f' with tag(s) {", ".join(tag for tag, _target in tag_rows)}' if tag_rows else ''
    deploy_command_row(res, step, started, 'ok',
                       f'pushed {sha[:12]} to {remote_name}/{default}{tags_note} (remote verified)')
    record.setdefault('push', {})[label] = sha
    deploy_ship_joint_record_write(data, record)
    return True


def _ship_verify_remote(main, default, sha, wt, remote_name, tag_rows, log) -> str:
    _name, _url, after, error = deploy_remote_state(main, default, log=log)
    if error:
        return f'cannot verify the push: {error}'
    if after != sha:
        return (f'remote sha {after[:12] or "(missing)"} differs from local '
                f'{sha[:12]} after the push')
    targets, tag_error = _remote_tags(wt, remote_name, log)
    if tag_error:
        return f'cannot verify remote tags: {tag_error}'
    for tag, target in tag_rows:
        if targets.get(tag) != target:
            return (f'remote tag {tag} is {targets.get(tag, "")[:12] or "(missing)"}, '
                    f'not {target[:12]} after the push')
    return ''
