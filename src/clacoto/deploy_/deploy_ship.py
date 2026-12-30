"""Ship a release: integrate, push, release, verify and bump pins.
Search: push landed branch and update the installed plugin, bump a pinned git dependency and
relock, land and release a plugin, ship a land to live, deploy ship, update installed plugin
after push, pins consumer worktrees, ship status, release list build switch rollback.
Documentation: deploy_ship
`deploy_ship` orders the steps, reports each row and returns the exit code. The release list,
switch, pins and read-only status live in their own modules; the machine release rules
are `deploy_lint --machine`.
    cct deploy_.deploy_ship <repo> [<branch> ...] --check
    cct deploy_.deploy_ship <repo> <branch> [<branch> ...] [--push] [--dry-run]
    cct deploy_.deploy_ship <repo> --resume [--push] [--pins]
    cct deploy_.deploy_ship <repo> --update [--dry-run]
    cct deploy_.deploy_ship --status <repo>
"""
import argparse
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path
from clacoto.deploy_.deploy_command import (
    DEPLOY_COMMAND_TIMEOUT,
    DEPLOY_COMMAND_GIT_TIMEOUT,
    DEPLOY_COMMAND_TAIL,
    DeployCommandLog,
    deploy_command_row,
    deploy_command_run,
    deploy_command_tail,
)
from clacoto.deploy_.deploy_git import deploy_git_need
from clacoto.deploy_.deploy_meta import deploy_meta_fill
from clacoto.deploy_.deploy_remote import (
    deploy_remote_state,
    deploy_remote_url,
)
from clacoto.deploy_.deploy_integrate import (
    deploy_integrate,
    deploy_integrate_format,
    deploy_integrate_profile,
)
from clacoto.deploy_.deploy_plugin import deploy_plugin_installed_info
from clacoto.deploy_.deploy_place import deploy_place
from clacoto.deploy_.deploy_precheck import deploy_precheck
from clacoto.deploy_.deploy_lekalo14 import (deploy_lekalo14_command, deploy_lekalo14_lock,
                                              deploy_lekalo14_lock_keep)
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.deploy_.deploy_ship_audit import (
    _ship_status_format,
    deploy_ship_audit_status,
)
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_CURRENT_LINK,
    DEPLOY_SHIP_RELEASE_DIR,
    DEPLOY_SHIP_VENVS_DIR,
    _ship_core_version,
    _ship_current_release,
    _ship_current_stamp,
    _ship_data_dir,
    _ship_data_dir_mismatch,
    _ship_live_commit,
    _ship_lock_release,
    _ship_new_release,
    _ship_package_rows,
    _ship_release_base,
    _ship_release_mark,
    _ship_release_merge,
    _ship_release_prepare,
    _ship_release_stamp,
)
from clacoto.deploy_.deploy_ship_pins import deploy_ship_pins, _ship_pins_step
from clacoto.pipeline_.pipeline_switch import pipeline_switch_run
from clacoto.deploy_.deploy_workdirs import deploy_workdirs_root
from clacoto.pipeline_.pipeline_mark import pipeline_mark_fault, pipeline_mark_read
from clacoto_tools.config_.config_root import config_root_git, config_root_main_root
from clacoto_tools.git_.git_command import git_command_ask, git_command_run
from clacoto_tools.git_.git_ref import (
    git_ref_default_branch,
    git_ref_is_ancestor,
    git_ref_rev_parse,
)

DEPLOY_SHIP_RELEASE_LOCK = 'ship.lock'
DEPLOY_SHIP_RELEASE_TAG = re.compile(r'^(?:clacoto(?:-tools)?-)?v\d+\.\d+\.\d+$')


def deploy_ship(repo, refs=None, push=False, dry_run=False, resume=False, pins=False,
                worktree_root='', claude_home=None, data_dir='', update=False) -> dict:
    """Ship one repository: integrate, optionally push, release, verify, and bump pins.

    Search: push landed branch and update the installed plugin, bump a pinned git dependency
    and relock, land and release a plugin, ship a land to live, deploy ship, update mode.
    """
    res = {
        'ok': False,
        'repo': '',
        'main': '',
        'default': '',
        'head': '',
        'remote': '',
        'steps': [],
        'commands': [],
        'error': '',
        'tail': '',
        'log': '',
        'next': '',
        'pins': [],
        'dry_run': bool(dry_run),
        'resume': bool(resume),
        'update': bool(update),
        'lock': '',
        'data_dir': '',
        'release': {},
    }
    log = DeployCommandLog(None)
    try:
        main, name, base, profile, default, head = _ship_target(
            repo, update, worktree_root)
        data = _ship_data_dir(data_dir, claude_home)
        res.update(
            repo=name,
            main=str(main or ''),
            base=str(base),
            default=default,
            head=head,
            data_dir=str(data),
        )
        mismatch = _ship_data_dir_mismatch(data_dir, claude_home)
        if mismatch:
            _ship_stop(res, log, 'data_dir', mismatch, main, base)
            return _ship_end(res, log, None, main, base)
        if not dry_run:
            log_path = base / (
                f'{name or "release"}-ship-'
                f'{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}.log')
            log = DeployCommandLog(log_path)
            res['log'] = str(log_path)
        wanted = list(refs or []) if not isinstance(refs, str) else [refs]
        if resume and not dry_run:
            log.write(f'# resume {main or "(release list)"} at {head}')
        if update and wanted:
            _ship_stop(
                res, log, 'update_refs', '--update takes no branches or commits', main, base)
            return _ship_end(res, log, None, main, base)
        if push and not resume and not _ship_mark_step(res, data, main, head, dry_run, wanted):
            return _ship_end(res, log, None, main, base)
        if not _ship_integrate_step(
                res, log, main, base, profile, update, resume, wanted, dry_run,
                pipeline_mark_read(data, main.name).get('tree', '') if main and push else ''):
            return _ship_end(res, log, None, main, base)
        if main:
            default = git_ref_default_branch(main)
            head = git_ref_rev_parse(main, default)
            profile = deploy_integrate_profile(main)
            res.update(default=default, head=head)
        if (push or resume) and not _ship_mark_step(res, data, main, head, dry_run, row='landed'):
            return _ship_end(res, log, None, main, base)
        if not _ship_push_step(
                res, log, main, default, head, profile, push, dry_run, pins):
            return _ship_end(res, log, None, main, base)
        if not _ship_deploy_lint_step(res, main, dry_run):
            return _ship_end(res, log, None, main, base)
        if not _ship_pattern_lock_step(res, data, main, claude_home, dry_run):
            return _ship_end(res, log, None, main, base)
        if not _ship_machine_lint_step(
                res, data, claude_home, 'before', dry_run,
                release_live=bool(resume or update)):
            return _ship_end(res, log, None, main, base)
        if not pipeline_switch_run(
                res, log, main, head, profile, data, claude_home, update, dry_run):
            return _ship_end(res, log, None, main, base)
        if res.get('lost_rules'):
            deploy_lekalo14_lock_keep(data, main.name, res['lost_rules'])
        if not res.get('pinned_library'):
            _ship_machine_lint_after(res, data, claude_home, dry_run)
        if not _ship_pins_stage(
                res, log, main, head, worktree_root, pins, dry_run):
            return _ship_end(res, log, None, main, base)
        res['ok'] = True
        return _ship_end(res, log, None, main, base)
    except Exception as bad:                         # noqa: BLE001 — one report, never a traceback
        res['error'] = str(bad) or type(bad).__name__
        res['tail'] = deploy_command_tail(f'{type(bad).__name__}: {bad}')
        if not any(one['result'] == 'failed' for one in res['steps']):
            deploy_command_row(
                res, 'ship', time.monotonic(), 'failed', res['error'], reason='error')
        log.write(f'FAILED: {res["error"]}')
        return _ship_end(
            res, log, None, main if res.get('main') else None,
            Path(res['base']) if res.get('base') else None)


def deploy_ship_status(repo, claude_home=None, data_dir='') -> dict:
    """Read-only status for one repository: land, push, install, services, release and pins.

    Search: ship status, is the land pushed, installed plugin version, service running,
    pinned consumer versions, deploy ship --status, current release list.
    """
    return deploy_ship_audit_status(repo, claude_home=claude_home, data_dir=data_dir)


def deploy_ship_format(res) -> str:
    """The compact terminal report: step/result/seconds/reason table, then what is live.

    Search: ship report table, ship failure reason and log path, ship status output.
    """
    if isinstance(res, dict) and 'landed' in res and 'steps' not in res:
        return _ship_status_format(res)
    lines = [
        f'ship {res.get("repo", "")}: {res.get("default", "")} @ '
        f'{(res.get("head") or "")[:12]}'
    ]
    if res.get('dry_run'):
        lines.append('dry-run: nothing is changed')
    lines.append(f'{"step":<12} {"result":<8} {"seconds":>8}  reason')
    for row in res.get('steps') or []:
        reason, detail = row.get('reason') or '', row.get('detail') or ''
        text = f'{reason}: {detail}' if reason and detail else (reason or detail)
        lines.append(
            f'{row["step"]:<12} {row["result"]:<8} {row["sec"]:>7.2f}s  {text}')
    release = res.get('release') if isinstance(res.get('release'), dict) else {}
    result = str(release.get('result') or '')
    if result == 'live' and release.get('stamp'):
        live = f'{release["stamp"]} (live)'
    elif result == 'rolled_back':
        live = f'{release.get("previous") or "previous environment"} (rolled back)'
    elif any(one['step'] == 'switch' and one['result'] == 'ok' for one in res.get('steps') or []):
        live = f'{release.get("stamp") or "the new environment"} (switched, not finished: --resume)'
    else:
        live = 'unchanged'
    lines.append(f'live: {live}')
    if res.get('commands'):
        lines.append('commands:')
        lines.extend(f'  $ {one}' for one in res['commands'])
    if res.get('ok'):
        if res.get('next'):
            lines.append(f'next: {res["next"]}')
        elif res.get('error'):
            lines.append(f'ok with a failure note: {res["error"]}')
    else:
        lines.append(f'FAILED: {res.get("error", "")}')
        tail = (res.get('tail') or '').strip()
        if res.get('consent'):
            # What a person consents to is shown whole: a cut list is a blind yes.
            lines.append(res['consent'])
        elif tail:
            lines.append('last relevant lines:')
            lines.extend(
                '  ' + one for one in tail.splitlines()[-DEPLOY_COMMAND_TAIL:])
    if getattr(res.get('lost_rules'), 'passed', False):
        lines += ['lost rules, only shown while the lock is open:', res['lost_rules'].tail]
    if res.get('log'):
        lines.append(f'log: {res["log"]}')
    if res.get('lock'):
        lines.append(f'lock: {res["lock"]}')
    return '\n'.join(lines)


def _ship_check_format(res) -> str:
    """The report of `--check`: a row per step, then every failure with its own lines."""
    lines = [f'check {res["repo"]}: {res["default"]} @ {res["head"][:12]}',
             f'{"step":<12} {"result":<8} {"seconds":>8}  reason']
    for row in res['steps']:
        lines.append(f'{row["step"]:<12} {row["result"]:<8} {row["sec"]:>7.2f}s  {row["detail"] or row["reason"]}')
    for row in res['steps']:
        if row.get('tail'):
            lines += ['', f'{row["step"]}:'] + ['  ' + one for one in row['tail'].splitlines()[-DEPLOY_COMMAND_TAIL:]]
    if res['consent']:
        lines += ['', res['consent']]
    lines.append('CHECKED: this state may be released' if res['ok'] else f'NOT READY: {res["error"]}')
    return '\n'.join(lines)


def _ship_lint_stops(res_lint):
    """Names, facts and files of the stopped rows in a `deploy_lint` report, in rule order."""
    stops = []
    for row in res_lint.get('rules') or []:
        if row.get('status') != 'stop':
            continue
        facts = [f"{one['fact']} ({one['file']})" if one.get('file') else str(one['fact'])
                 for one in row.get('findings') or [] if one.get('fact')]
        stops.append((row.get('rule', ''), '; '.join(facts)))
    return stops


def _ship_lint_text(stops):
    """The rule names a result must carry; the first finding fact follows each name."""
    return ', '.join(name if not fact else f'{name}: {fact}' for name, fact in stops)


def _ship_deploy_lint_step(res, main, dry_run):
    """Repository rules of `deploy_lint` before the release list is prepared.

    A stop means the release never starts; a release-only rule (`release_tree_clean`, tags,
    cross-repository pins, unreleased entries) is included here because this is the release.
    """
    started = time.monotonic()
    if dry_run:
        deploy_command_row(res, 'deploy_lint', started, 'skipped', reason='dry-run')
        return True
    try:
        out = deploy_lint(str(main))
    except Exception as bad:                         # noqa: BLE001 — a broken check holds the release
        text = f'deploy_lint crashed: {type(bad).__name__}: {bad}'
        deploy_command_row(res, 'deploy_lint', started, 'failed', text,
                                    reason='deploy lint')
        res['error'] = text
        return False
    stops = _ship_lint_stops(out)
    if stops:
        text = _ship_lint_text(stops)
        deploy_command_row(res, 'deploy_lint', started, 'failed', text,
                                    reason='deploy lint')
        res['error'] = f'deploy_lint stop: {text}'
        return False
    deploy_command_row(res, 'deploy_lint', started, 'ok',
                                f'{len(out.get("rules") or [])} repository rules pass')
    return True


def _ship_mark_step(res, data, main, head, dry_run, refs=(), row='checked'):
    """A release starts only with the mark of `--check` for exactly this state."""
    started = time.monotonic()
    if dry_run or not main:
        deploy_command_row(res, row, started, 'skipped', reason='dry-run' if dry_run else 'no repository')
        return True
    fault = pipeline_mark_fault(data, main.name, main, _ship_current_stamp(data), refs, head)
    if not fault:
        deploy_command_row(res, row, started, 'ok', 'both halves were checked for this state')
        return True
    command = ' '.join(['cct deploy_.deploy_ship', *(shlex.quote(str(one)) for one in (main, *refs)), '--check'])
    deploy_command_row(res, row, started, 'failed', fault, reason='not_checked', error=fault)
    res['error'], res['tail'] = f'{fault}; first: {command}', command
    return False


def _ship_pattern_lock_step(res, data, main, claude_home, dry_run):
    """No rule of `.lekalo14` is lost since the commit this machine runs, unless a person consents.

    The base is the live commit, not the last tag or the default branch: a rule softened in a
    landing that was never released would otherwise already be "before". The consent is read by
    `lekalo14` from `LEKALO14_CONSENT` in the environment of this command and from nowhere else.
    """
    started = time.monotonic()

    def stop(text, tail=''):
        deploy_command_row(res, 'pattern_lock', started, 'failed', text,
                                    reason='pattern lock', error=text)
        res['error'], res['consent'] = f'pattern_lock stop: {text}', tail
        return False

    def skip(reason):
        deploy_command_row(res, 'pattern_lock', started, 'skipped', reason=reason)
        return True

    if dry_run or not main:
        return skip('dry-run' if dry_run else 'no repository')
    live = _ship_live_commit(data, main, claude_home)
    if not live:
        return skip('nothing of this repository is live yet')
    if not config_root_git(main, 'rev-parse', '--verify', f'{live}^{{commit}}'):
        return stop(f'the live commit {live[:12]} is not in this checkout: run git fetch')
    if not (Path(main) / '.lekalo14').is_dir():
        if config_root_git(main, 'ls-tree', live, '.lekalo14'):
            return stop('the folder .lekalo14 is gone: put it back')
        return skip('no .lekalo14 folder')
    if not deploy_lekalo14_command():
        return stop('lekalo14 is not installed beside this python: '
                    'uv pip install -r requirements-dev.txt')
    lock = deploy_lekalo14_lock(main, data, Path(main).name, live,
                                f'cct deploy_.deploy_ship {shlex.quote(str(main))} --resume --push')
    if lock.fault:
        return stop(lock.fault, lock.tail)
    res['lost_rules'] = lock
    deploy_command_row(res, 'pattern_lock', started, 'ok',
                                'the lock is open: rules are lost and only shown' if lock.passed
                                else lock.tail or live[:12])
    return True


def _ship_machine_lint_step(res, data, claude_home, stage, dry_run, release_live=False):
    """Machine rules in the `before` or `after` stage, read-only against the machine."""
    step = 'machine_lint' if stage == 'before' else 'machine_lint_after'
    started = time.monotonic()
    if dry_run:
        deploy_command_row(res, step, started, 'skipped', reason='dry-run')
        return True
    try:
        out = deploy_lint(machine=True, data_dir=str(data),
                          claude_home=claude_home, stage=stage,
                          release_live=release_live)
    except Exception as bad:                         # noqa: BLE001 — report the check failure by name
        text = f'machine_lint {stage} crashed: {type(bad).__name__}: {bad}'
        deploy_command_row(res, step, started, 'failed', text,
                                    reason='machine lint')
        res['error'] = text
        return False
    stops = _ship_lint_stops(out)
    if stops:
        text = _ship_lint_text(stops)
        deploy_command_row(res, step, started, 'failed', text,
                                    reason=f'machine lint {stage}')
        res['error'] = f'machine_lint {stage} stop: {text}'
        return False
    waiting = [row.get('rule', '') for row in out.get('rules') or []
               if row.get('waiting_for')]
    detail = f'{len(out.get("rules") or [])} machine rules pass'
    if waiting:
        detail += f'; waiting: {", ".join(waiting)}'
    deploy_command_row(res, step, started, 'ok', detail)
    return True


def _ship_machine_lint_after(res, data, claude_home, dry_run):
    """After live check: a stop cannot unmake the live release, so it is a named result note."""
    if dry_run:
        _ship_machine_lint_step(res, data, claude_home, 'after', dry_run)
        return res
    started = time.monotonic()
    try:
        out = deploy_lint(machine=True, data_dir=str(data),
                          claude_home=claude_home, stage='after')
    except Exception as bad:                         # noqa: BLE001 — keep the live release, name the check
        text = f'machine_lint after crashed: {type(bad).__name__}: {bad}'
        deploy_command_row(res, 'machine_lint_after', started, 'failed', text,
                                    reason='machine lint after')
        res['error'] = text
        return res
    stops = _ship_lint_stops(out)
    if stops:
        text = _ship_lint_text(stops)
        deploy_command_row(res, 'machine_lint_after', started, 'failed', text,
                                    reason='machine lint after')
        res['error'] = f'machine_lint after stop: {text}'
        return res
    deploy_command_row(res, 'machine_lint_after', started, 'ok',
                                f'{len(out.get("rules") or [])} machine rules pass')
    return res


def _ship_target(repo, update, worktree_root):
    if update and not repo:
        return None, '', deploy_workdirs_root(worktree_root), {}, '', ''
    resolved = Path(repo).resolve()
    place = deploy_place(resolved)
    main = config_root_main_root(Path(place['git_root']).resolve())
    if place['subdir']:
        main = main / place['subdir']
    if not config_root_git(main, 'rev-parse', '--git-dir'):
        raise RuntimeError(f'{main} is not a git repository')
    default = git_ref_default_branch(main)
    return (
        main,
        main.name,
        deploy_workdirs_root(worktree_root),
        deploy_integrate_profile(main),
        default,
        git_ref_rev_parse(main, default),
    )


def _ship_check_main(repo):
    """The package main checkout that a release check reads for `--repo`."""
    place = deploy_place(Path(repo).resolve())
    main = Path(config_root_main_root(Path(place['git_root']).resolve()))
    return (main / place['subdir']) if place['subdir'] else main


def _ship_integrate_step(res, log, main, base, profile, update, resume, wanted, dry_run, checked=''):
    started = time.monotonic()
    if update:
        deploy_command_row(
            res, 'integrate', started, 'skipped',
            'update mode: no landing, no push', reason='update')
    elif resume:
        deploy_command_row(
            res, 'integrate', started, 'skipped',
            'already landed (--resume)', reason='resume')
    elif not wanted:
        return _ship_stop(
            res, log, 'no_refs',
            'name at least one branch or commit to integrate (or use --resume)',
            main, base)
    elif dry_run:
        cmd = 'cct deploy_.deploy_integrate %s %s --land' % (
            shlex.quote(str(main)),
            ' '.join(shlex.quote(str(one)) for one in wanted))
        res['commands'].append(cmd)
        deploy_command_row(
            res, 'integrate', started, 'skipped', cmd, reason='dry-run')
    else:
        log.write(f'# integrate {main}: {wanted}')
        try:
            got = deploy_integrate(
                str(main), wanted, land=True, worktree_root=str(base), checked_tree=str(checked))
        except Exception as bad:                     # noqa: BLE001 — crash is a failed row
            message = str(bad) or type(bad).__name__
            return _ship_fail(
                res, log, 'integrate', started, message, 'integrate_failed',
                tail=deploy_command_tail(message), main=main, base=base)
        log.write(deploy_integrate_format(got))
        if not got.get('ok'):
            message = got.get('error') or 'integrate failed'
            return _ship_fail(
                res, log, 'integrate', started,
                f'{message} (full output: {got.get("log") or res["log"]})',
                'integrate_failed',
                tail=deploy_command_tail(deploy_integrate_format(got)),
                main=main, base=base)
        deploy_command_row(
            res, 'integrate', started, 'ok',
            f'{got.get("head", "")[:12]} landed on {got.get("default", "")}',
            reason='')
    return True


def _ship_stop(res, log, reason, message, main, base):
    deploy_command_row(
        res, 'ship' if reason != 'no_refs' else 'integrate',
        time.monotonic(), 'failed', message, reason=reason, error=message)
    res['error'] = message
    return False


def _ship_fail(res, log, step, started, message, reason, tail='', main=None, base=None):
    res['error'] = message
    res['tail'] = tail or deploy_command_tail(message)
    deploy_command_row(
        res, step, started, 'failed', message, reason=reason,
        error=message, tail=res['tail'])
    return False


def _ship_push_fail(res, started, message, reason, tail=''):
    deploy_command_row(
        res, 'push', started, 'failed', message, reason=reason,
        error=message, tail=tail)
    res['error'] = message
    return False


def _ship_local_release_tags(main, head):
    """The local release tags on `head`, sorted; empty when git names none.

    A package in a git subdirectory only picks its own `<package>-vX.Y.Z` tags; the root
    package keeps the plain `v` and `clacoto-v`/`clacoto-tools-v` shapes.
    """
    text = git_command_ask(main, 'tag', '--points-at', head)
    place = deploy_place(main)
    tags = [one for one in str(text or '').splitlines()]
    if place['subdir']:
        prefix = place['tag_prefix']
        return sorted(one for one in tags
                      if one.startswith(prefix)
                      and DEPLOY_SHIP_RELEASE_TAG.fullmatch(one[len(prefix):]))
    return sorted(one for one in tags if DEPLOY_SHIP_RELEASE_TAG.fullmatch(one))


def _ship_remote_tag_targets(main, remote_name, log):
    """`(name -> target commit, error)` for the remote's tags."""
    done = deploy_command_run(
        ['git', '-C', str(main), 'ls-remote', '--tags', remote_name],
        cwd=main, log=log, timeout=DEPLOY_COMMAND_GIT_TIMEOUT)
    if done['rc'] != 0:
        return {}, (deploy_command_tail(done['out'], 1)
                    or f'ls-remote rc {done["rc"]}')
    direct, peeled = {}, {}
    for line in done['out'].splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[1].startswith('refs/tags/'):
            continue
        sha, name = parts[0], parts[1][len('refs/tags/'):]
        if name.endswith('^{}'):
            peeled[name[:-3]] = sha
        else:
            direct[name] = sha
    targets = {name: peeled.get(name, sha) for name, sha in direct.items()}
    for name, sha in peeled.items():
        targets.setdefault(name, sha)
    return targets, ''


def _ship_tags_to_push(main, remote_name, local_tags, head, log):
    """`(tags to push, reason, message)`; a remote tag at another commit is a conflict."""
    if not local_tags:
        return [], '', ''
    targets, error = _ship_remote_tag_targets(main, remote_name, log)
    if error:
        return [], 'tag_check_failed', f'cannot read remote tags: {error}'
    missing, conflict = [], []
    for tag in local_tags:
        if tag not in targets:
            missing.append(tag)
        elif targets[tag] != head:
            conflict.append((tag, targets[tag]))
    if conflict:
        tag, sha = conflict[0]
        more = f' (+{len(conflict) - 1} more)' if len(conflict) > 1 else ''
        return [], 'tag_conflict', (
            f'remote tag {tag} already exists at {sha[:12]}, not {head[:12]} '
            f'— refusing to move or overwrite it{more}')
    return missing, '', ''


def _ship_push_step(res, log, main, default, head, profile, push, dry_run, pins):
    if res.get('update'):
        deploy_command_row(
            res, 'push', time.monotonic(), 'skipped',
            'update mode: no landing, no push', reason='update')
        return True
    started = time.monotonic()
    remote_name, _url, remote_sha, remote_error = deploy_remote_state(
        main, default, log=log)
    next_command = _ship_next_command(res['main'], push=True, pins=pins)
    if remote_error:
        if not push:
            deploy_command_row(
                res, 'push', started, 'skipped', next_command, reason='push_required')
            return _ship_skip_after_push(res, next_command, remote_sha)
        reason = 'no_remote' if remote_error == 'no remote configured' else 'remote_unreadable'
        return _ship_push_fail(
            res, started, f'cannot read the remote: {remote_error}', reason)
    same_remote = bool(remote_sha and remote_sha == head)
    if same_remote and not push:
        deploy_command_row(
            res, 'push', started, 'skipped',
            f'{remote_name}/{default} already at {head[:12]}', reason='already_pushed')
        res['remote'] = remote_sha
        return True
    if not push:
        deploy_command_row(
            res, 'push', started, 'skipped', next_command, reason='push_required')
        return _ship_skip_after_push(res, next_command, remote_sha)
    if not remote_name or not deploy_remote_url(main, remote_name):
        return _ship_push_fail(
            res, started, 'no remote configured — cannot push the default branch', 'no_remote')
    local_tags = _ship_local_release_tags(main, head)
    tags_to_push, tag_reason, tag_message = _ship_tags_to_push(
        main, remote_name, local_tags, head, log)
    if tag_reason:
        return _ship_push_fail(res, started, tag_message, tag_reason)
    if same_remote and not tags_to_push:
        deploy_command_row(
            res, 'push', started, 'skipped',
            f'{remote_name}/{default} already at {head[:12]}', reason='already_pushed')
        res['remote'] = remote_sha
        return True
    push_ref = f'{head}:refs/heads/{default}'
    tag_refs = [f'refs/tags/{tag}:refs/tags/{tag}' for tag in tags_to_push]
    push_argv = ['git', '-C', str(main), 'push', '--atomic', remote_name, push_ref, *tag_refs]
    if dry_run:
        if remote_sha:
            res['commands'].append(
                f'git -C {shlex.quote(str(main))} fetch '
                f'{shlex.quote(remote_name)} {shlex.quote(default)}')
        res['commands'].append(' '.join(shlex.quote(one) for one in push_argv))
        _ship_check_commands(res, main, profile, remote_sha, head)
        deploy_command_row(
            res, 'push', started, 'skipped',
            '; '.join(res['commands'][-2:]), reason='dry-run')
        res['remote'] = remote_sha
        return True
    rc, _out, _err = git_command_run(main, 'cat-file', '-e', f'{remote_sha}^{{commit}}')
    if rc != 0 and remote_sha:
        fetch = deploy_command_run(
            ['git', '-C', str(main), 'fetch', remote_name, default],
            cwd=main, log=log, timeout=DEPLOY_COMMAND_GIT_TIMEOUT)
        if fetch['rc'] != 0:
            return _ship_push_fail(
                res, started,
                f'fetching {remote_name}/{default} failed: '
                f'{deploy_command_tail(fetch["out"], 1)}',
                'push_fetch_failed', deploy_command_tail(fetch['out']))
    if remote_sha and not git_ref_is_ancestor(main, remote_sha, head):
        return _ship_push_fail(
            res, started,
            f'remote {remote_name}/{default} at {remote_sha[:12]} '
            f'is not an ancestor of local {head[:12]} — refusing a non-fast-forward push',
            'diverged_remote')
    check_ok, check_reason, check_tail = _ship_push_checks(
        main, profile, remote_sha, head, log)
    if not check_ok:
        return _ship_push_fail(
            res, started, f'push check refused: {check_reason}',
            'push_gate_failed', check_tail)
    log.write(f'# push {remote_name} {push_ref} {", ".join(tag_refs)}: {head[:12]}')
    done = deploy_command_run(
        push_argv, cwd=main, log=log, timeout=DEPLOY_COMMAND_GIT_TIMEOUT)
    if done['rc'] != 0:
        return _ship_push_fail(
            res, started,
            f'git push failed (rc {done["rc"]}): '
            f'{deploy_command_tail(done["out"], 1)}',
            'push_failed', deploy_command_tail(done['out']))
    _name, _url, after, error = deploy_remote_state(
        main, default, log=log)
    if error:
        return _ship_push_fail(
            res, started, f'cannot verify the push: {error}', 'push_verify_failed')
    if after != head:
        return _ship_push_fail(
            res, started,
            f'remote sha {after[:12] or "(missing)"} differs from local '
            f'{head[:12]} after the push',
            'push_sha_mismatch')
    tags_note = f' with tag {", ".join(tags_to_push)}' if tags_to_push else ''
    deploy_command_row(
        res, 'push', started, 'ok',
        f'pushed {head[:12]} to {remote_name}/{default}{tags_note} (remote verified)',
        reason='')
    res['remote'] = after
    return True


def _ship_skip_after_push(res, next_command, remote_sha):
    res['remote'] = remote_sha
    res['next'] = next_command
    for step in ('release_list', 'build', 'check', 'switch',
                 'publish', 'restart', 'pins'):
        deploy_command_row(
            res, step, time.monotonic(), 'skipped',
            f'not run: {next_command}', reason='push_required')
    res['ok'] = True
    return False


def _ship_pins_stage(res, log, main, head, worktree_root, pins, dry_run):
    if not pins:
        deploy_command_row(
            res, 'pins', time.monotonic(), 'skipped',
            '--pins not requested', reason='not_requested')
        return True
    row = _ship_pins_step(res, log, main, head, worktree_root, dry_run)
    if row['result'] == 'failed':
        res['error'] = row.get('error') or row['detail']
        res['tail'] = row.get('tail') or res['tail']
        return False
    return True


def _ship_check_commands(res, main, profile, remote_sha, head):
    if str(profile.get('identity_email') or '').strip():
        base = remote_sha or f'{git_ref_default_branch(main)}~1'
        res['commands'].append(
            f'git -C {shlex.quote(str(main))} log --format=... '
            f'{shlex.quote(base)}..{shlex.quote(head)}  # identity check')
    res['commands'].append(
        f'python -m clacoto.deploy_.deploy_precheck {shlex.quote(str(main))} --only private')


def _ship_push_checks(main, profile, remote_sha, head, log):
    email = str(profile.get('identity_email') or '').strip()
    if email:
        want_name = str(profile.get('identity_name') or '').strip()
        argv = ('rev-list', f'{remote_sha}..{head}') if remote_sha else (
            'rev-list', head, '--not', '--remotes')
        try:
            rc, out, err = git_command_run(main, *argv)
        except RuntimeError as bad:
            rc, out, err = 1, '', str(bad)
        if rc != 0:
            why = deploy_command_tail(err or out, 1) or f'git rev-list exited {rc}'
            message = f'identity check cannot read commits: {why}'
            log.write(f'# identity check: {message}')
            return False, message, message
        shas = (out or '').split()
        bad = []
        for sha in shas:
            try:
                rc, out, err = git_command_run(
                    main, 'show', '-s', '--format=%ae%x00%ce%x00%an%x00%cn', sha)
            except RuntimeError as bad_error:
                rc, out, err = 1, '', str(bad_error)
            if rc != 0:
                why = deploy_command_tail(err or out, 1) or f'git show exited {rc}'
                message = f'identity check cannot read commit {sha[:12]}: {why}'
                log.write(f'# identity check: {message}')
                return False, message, message
            line = (out or '').strip()
            parts = line.split('\x00') if line else []
            if len(parts) != 4:
                message = (
                    f'identity check cannot parse commit {sha[:12]} '
                    f'from git show: {line or "(empty)"}')
                log.write(f'# identity check: {message}')
                return False, message, message
            ae, ce, an, cn = parts
            if ae.lower() != email.lower() or ce.lower() != email.lower():
                bad.append(
                    f'{sha[:12]}: author {ae}, committer {ce} — expected {email}')
            elif want_name and (an != want_name or cn != want_name):
                bad.append(
                    f'{sha[:12]}: author name {an!r}, committer name {cn!r} — '
                    f'expected {want_name!r}')
        log.write(f'# identity check: {len(shas)} commit(s) checked against {email}')
        if bad:
            log.write('\n'.join(bad))
            message = 'identity mismatch: ' + '; '.join(bad)
            return False, message, '\n'.join(bad)
    try:
        found = deploy_precheck(str(main), only=('private',))
    except Exception as bad:                         # noqa: BLE001 — a check that cannot run refuses
        message = f'privacy precheck failed to run: {bad}'
        return False, message, message
    stops = [one for one in found if one.get('level') == 'stop']
    log.write(f'# privacy precheck: {len(stops)} stop(s)')
    if stops:
        lines = [f'{one.get("where", "")}: {one.get("what", "")}' for one in stops]
        log.write('\n'.join(lines))
        message = 'privacy precheck stop: ' + '; '.join(lines)
        return False, message, '\n'.join(lines)
    return True, '', ''


def _ship_next_command(repo, push=False, pins=False):
    parts = ['cct', 'deploy_.deploy_ship', shlex.quote(str(repo)), '--resume']
    if push:
        parts.append('--push')
    if pins:
        parts.append('--pins')
    return ' '.join(parts)


def _ship_logs_prune(base, repo, keep_path):
    if not repo:
        return
    try:
        logs = sorted(
            base.glob(f'{repo}-ship-*.log'),
            key=lambda one: one.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for one in logs[5:]:
        if str(one) != str(keep_path):
            try:
                one.unlink()
            except OSError:
                pass


def _ship_end(res, log, lock_handle, main, base):
    _ship_lock_release(lock_handle)
    try:
        if res.get('log') and base is not None:
            _ship_logs_prune(Path(base), res.get('repo', ''), res['log'])
    except OSError:
        pass
    return res


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog='deploy_ship',
        description='Ship a landed default branch: release list, build, check, switch, '
                    'plugin copies, restart, live check, pins.')
    ap.add_argument('repo', nargs='?', default='', help='the repository to ship')
    ap.add_argument('refs', nargs='*',
                    help='branches or commits to integrate (not with --resume/--update)')
    ap.add_argument('--push', action='store_true',
                    help='push the default branch fast-forward-only (never without this flag)')
    ap.add_argument('--dry-run', action='store_true',
                    help='print every command; change nothing')
    ap.add_argument('--check', action='store_true',
                    help='do everything up to the switch on a copy, both halves at once; a release needs it')
    ap.add_argument('--resume', action='store_true',
                    help='the default branch is already landed: run only the remaining steps')
    ap.add_argument('--update', action='store_true',
                    help='§ 6.5 update mode: no landing and no push, release steps only')
    ap.add_argument('--pins', action='store_true',
                    help='prepare pin-bump worktree branches in consumer repos')
    ap.add_argument('--with', dest='with_specs', action='append', default=[], metavar='PLUGIN[:BRANCH]',
                    help='a plugin of the shared repository in one joint release; repeat per plugin')
    ap.add_argument('--status', action='store_true',
                    help='report landed/pushed/installed/running/pinned and exit')
    ap.add_argument('--worktree-root', default='',
                    help='base directory for the integration worktree and log')
    ap.add_argument('--claude-home', default='',
                    help='the Claude home holding installed_plugins.json')
    ap.add_argument('--data-dir', default='',
                    help='the runtime data directory (default: CLAUDE_PLUGIN_DATA or the reader rule)')
    ns = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if not ns.repo and not ns.update:
        ap.error('name a repository')
    if ns.status:
        if not ns.repo:
            ap.error('--status needs a repository')
        res = deploy_ship_audit_status(
            ns.repo, claude_home=ns.claude_home or None, data_dir=ns.data_dir)
        print(deploy_ship_format(res))
        return 0 if res.get('ok') else 1
    if ns.check:
        if not ns.repo or ns.push or ns.resume or ns.update or ns.dry_run:
            ap.error('--check takes a repository and branches, nothing else')
        home = ns.claude_home or None
        if ns.with_specs:
            from clacoto.pipeline_.pipeline_joint import (  # noqa: PLC0415
                pipeline_joint_prepare_check, pipeline_joint_format)
            res = pipeline_joint_prepare_check(
                _ship_check_main(ns.repo), ns.refs, ns.with_specs,
                worktree_root=ns.worktree_root, data_dir=ns.data_dir,
                claude_home=home)
            print(pipeline_joint_format(res))
            return 0 if res.get('ok') else 1
        # The check stands on the modules of the release, so it is loaded by its own flag.
        from clacoto.pipeline_.pipeline_release import pipeline_release_check  # noqa: PLC0415
        res = pipeline_release_check(_ship_check_main(ns.repo), ns.refs,
                                     _ship_data_dir(ns.data_dir, home), home, ns.worktree_root)
        print(_ship_check_format(res))
        return 0 if res['ok'] else 1
    if ns.with_specs:
        if ns.update or ns.pins or ns.dry_run or not (ns.push or ns.resume):
            ap.error('--with is used with --check, --push or --resume')
        from clacoto.deploy_.deploy_ship_joint_release import (  # noqa: PLC0415
            deploy_ship_joint_release_run)
        res = deploy_ship_joint_release_run(
            _ship_check_main(ns.repo), ns.refs, ns.with_specs, push=ns.push,
            resume=ns.resume, worktree_root=ns.worktree_root, data_dir=ns.data_dir,
            claude_home=ns.claude_home or None)
        print(deploy_ship_format(res))
        return 0 if res.get('ok') else 1
    if ns.resume and ns.refs:
        ap.error('--resume runs the remaining steps of an already landed branch and takes no refs')
    if ns.update and ns.refs:
        ap.error('--update takes no branches or commits')
    res = deploy_ship(
        ns.repo, ns.refs, push=ns.push, dry_run=ns.dry_run,
        resume=ns.resume, pins=ns.pins, worktree_root=ns.worktree_root,
        claude_home=ns.claude_home or None, data_dir=ns.data_dir, update=ns.update)
    print(deploy_ship_format(res))
    return 0 if res.get('ok') else 1


if __name__ == '__main__':
    raise SystemExit(_main())
