"""The joint release check: core and every named plugin at their prepared commits.

Search: joint release check, several packages in one release, check core and plugins together,
joint release mark, limited joint check workers.
Documentation: pipeline

The landing branch checks the core at the prepared core commit with its dependent suites,
except the plugins of this joint release. Each plugin branch checks one plugin package in
the prepared shared worktree against that core commit. The installation branch builds one
environment carrying the core and every plugin, then checks its services and data. The
branches run side by side, limited by `release.joint_workers`.
"""
import os
import shlex
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from clacoto.deploy_.deploy_command import (
    deploy_command_row,
    deploy_command_run,
    deploy_command_tail,
)
from clacoto.deploy_.deploy_plugin import deploy_plugin_identity, deploy_plugin_installed_info
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_integrate import deploy_integrate_profile
from clacoto.deploy_.deploy_ship_joint import (
    _joint_env,
    _joint_url_mappings,
    deploy_ship_joint_record_write,
    deploy_ship_joint_release_prepare,
)
from clacoto.deploy_.deploy_ship_release import (
    _ship_check_ranges,
    _ship_current_stamp,
    _ship_data_dir,
    _ship_pinned_consumer_conflicts,
)
from clacoto.deploy_.deploy_workdirs import deploy_workdirs_root
from clacoto.pipeline_.pipeline import PipelineStep, PipelineStop, pipeline_run
from clacoto.pipeline_.pipeline_mark import pipeline_mark_around, pipeline_mark_write
from clacoto.pipeline_.pipeline_step_checks import _checks
from clacoto.pipeline_.pipeline_step_data import pipeline_step_data
from clacoto.pipeline_.pipeline_step_dependent import _dependent
from clacoto.pipeline_.pipeline_step_downstream import _downstream
from clacoto.pipeline_.pipeline_step_environment import pipeline_step_environment
from clacoto.pipeline_.pipeline_step_lock import pipeline_step_lock
from clacoto.pipeline_.pipeline_step_services import pipeline_step_services
from clacoto_tools.config_.config_setting import config_setting_get
from clacoto_tools.git_.git_command import git_command_ask
from clacoto_tools.git_.git_ref import git_ref_rev_parse


@dataclass
class JointInstallRun:
    """What the installation branch of a joint check shares with the ordinary release steps."""

    main: Path
    package: Path
    copy: Path
    data_dir: Path
    claude_home: object
    profile: dict
    folder: Path
    refs: list = field(default_factory=list)
    consent: str = ''
    pinned: str = ''
    release: dict = field(default_factory=dict)
    python: str = ''
    records: list = field(default_factory=list)


def pipeline_joint_prepare_check(core_repo, refs, with_specs, worktree_root='', data_dir='',
                            claude_home=None) -> dict:
    """Prepare and check one joint release, reporting every branch failure together.

    Search: joint release check command, check several packages in one release, check the core and its plugins before pushing a release, verify core and plugins together before the push, run the joint check before a release push
    """
    from clacoto.deploy_.deploy_ship_joint import deploy_ship_joint_prepare as prepare
    data_dir = _ship_data_dir(data_dir, claude_home)
    try:
        record = prepare(core_repo, refs, with_specs, worktree_root=worktree_root,
                         data_dir=data_dir, claude_home=claude_home)
    except Exception as bad:  # noqa: BLE001 — prepare failure is the check answer
        message = str(bad) or type(bad).__name__
        return {'ok': False, 'repo': '', 'default': '', 'head': '', 'tree': '',
                'steps': [], 'error': message, 'consent': '', 'record': {},
                'release': {}, 'core': {}, 'shared': {}}
    return pipeline_joint_check(record, data_dir, claude_home=claude_home,
                                worktree_root=worktree_root)


def pipeline_joint_check(record: dict, data_dir, claude_home=None,
                         worktree_root='') -> dict:
    """Run the joint check over an already prepared record and write its marks.

    Search: joint check pipeline, check prepared core and plugins together.
    """
    core = record.get('core') or {}
    shared = record.get('shared') or {}
    core_name = str(record.get('name') or '')
    res = {'ok': False, 'repo': core_name, 'default': core.get('default') or '',
           'head': core.get('sha') or '', 'tree': core.get('tree') or '',
           'steps': [], 'error': '', 'consent': '', 'record': record,
           'release': {}, 'core': core, 'shared': shared, 'live': ''}
    fault = _prepared_fault(record)
    if fault:
        res['error'] = fault
        res['steps'] = [{'step': 'prepared', 'result': 'failed', 'sec': 0.0,
                         'detail': fault, 'reason': 'prepared_changed', 'error': fault,
                         'repo': core_name}]
        return res
    data = Path(data_dir)
    root = deploy_workdirs_root(worktree_root)
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f'{core_name}-joint-check-', dir=root))
    base_log = folder / 'logs'
    base_log.mkdir(parents=True, exist_ok=True)
    live = _ship_current_stamp(data)
    res['live'] = live
    try:
        ready = deploy_ship_joint_release_prepare(data, record, claude_home, folder=folder)
    except Exception as bad:  # noqa: BLE001 — a broken release list is the check answer
        message = str(bad) or type(bad).__name__
        res['error'] = message
        res['steps'] = [{'step': 'versions', 'result': 'failed', 'sec': 0.0,
                         'detail': message, 'reason': 'release_list', 'error': message,
                         'repo': f'{core_name}-installation'}]
        return res
    if not ready.get('merged'):
        message = 'no packages in the joint release list'
        res['error'] = message
        res['steps'] = [{'step': 'versions', 'result': 'failed', 'sec': 0.0,
                         'detail': message, 'reason': 'release_empty', 'error': message,
                         'repo': f'{core_name}-installation'}]
        return res
    res['release'] = {'stamp': ready['stamp'], 'result': 'checked',
                      'packages': ready['merged']}
    plugin_specs = list(shared.get('plugins') or [])
    released_plugins = [str(one.get('folder') or '') for one in plugin_specs]
    mappings = _joint_url_mappings([
        (Path(core.get('repo') or ''), Path(core.get('worktree') or '')),
        (Path(shared.get('repo') or ''), Path(shared.get('worktree') or '')),
    ])
    uv_cache = root / f'{core_name}-joint-uv-cache'
    bucket = {}
    workers = max(1, min(_joint_workers(), 2 + len(plugin_specs)))
    started = time.monotonic()
    with _joint_env(mappings, str(uv_cache)):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            jobs = [('core', lambda: _core_branch(record, base_log, released_plugins)),
                    ('installation', lambda: _installation_branch(
                        record, ready, data, claude_home, folder))]
            for index, plugin in enumerate(plugin_specs):
                key = f'plugin:{index}'
                jobs.append((key, lambda one=plugin: _plugin_branch(record, one, base_log)))
            futures = []
            for key, action in jobs:
                futures.append(pool.submit(_branch_call, key, action, bucket))
            for future in futures:
                future.result()
    elapsed = round(time.monotonic() - started, 3)
    res['sec'] = elapsed
    order = ['core', *[f'plugin:{index}' for index in range(len(plugin_specs))],
             'installation']
    combined = []
    branch_errors = []
    for key in order:
        branch = bucket.get(key) or {'steps': [], 'error': 'branch returned no answer'}
        rows = _branch_rows(branch, str(branch.get('repo') or key))
        combined.extend(rows)
        if branch.get('error'):
            branch_errors.append(str(branch['error']))
    res['steps'] = combined
    res['ok'] = bool(combined) and all(not _joint_failed(one) for one in combined) \
        and not branch_errors
    if not res['ok']:
        errors = [one.get('error') or one.get('detail') or '' for one in combined
                  if _joint_failed(one)]
        res['error'] = '; '.join(errors or branch_errors) or 'joint check failed'
        try:
            record['check'] = {'ok': False, 'live': live, 'at': time.strftime(
                '%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'error': res['error']}
            deploy_ship_joint_record_write(data, record)
        except Exception:  # noqa: BLE001 — a failing branch must not hide its report
            pass
        return res
    prepared = {
        'ref': record.get('ref') or '',
        'core': {'sha': core.get('sha') or '', 'tree': core.get('tree') or ''},
        'shared': {'sha': shared.get('sha') or '', 'tree': shared.get('tree') or ''},
        'plugins': {str(one.get('folder') or '.'): {
            'name': one.get('name') or '', 'sha': one.get('commit') or '',
            'tags': list(one.get('tags') or []), 'version': one.get('version') or ''}
            for one in plugin_specs},
    }
    core_main = Path(core.get('repo') or '')
    shared_main = Path(shared.get('repo') or '')
    named_core = {str(ref): git_ref_rev_parse(core_main, ref)
                  for ref in core.get('refs') or []}
    named_shared = {}
    for one in plugin_specs:
        branch = str(one.get('branch') or '')
        if branch:
            named_shared[branch] = git_ref_rev_parse(shared_main, branch)
    shared_name = shared_main.name
    mark_core = {'repo': core_name, 'tree': core.get('tree') or '',
                 'base': core.get('base') or '', 'refs': named_core,
                 'live': live, 'around': pipeline_mark_around(core_main),
                 'sha': core.get('sha') or '', 'prepared': prepared}
    mark_shared = {'repo': shared_name, 'tree': shared.get('tree') or '',
                   'base': shared.get('base') or '', 'refs': named_shared,
                   'live': live, 'around': pipeline_mark_around(shared_main),
                   'sha': shared.get('sha') or '', 'prepared': prepared}
    pipeline_mark_write(data, core_name, mark_core)
    pipeline_mark_write(data, shared_name, mark_shared)
    core['named'] = named_core
    shared['named'] = named_shared
    record['check'] = {'ok': True, 'live': live, 'stamp': ready['stamp'],
                       'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                       'sec': elapsed}
    res['record'] = record
    res['core'] = core
    res['shared'] = shared
    res['release'] = {'stamp': ready['stamp'], 'result': 'checked',
                      'packages': ready['merged']}
    deploy_ship_joint_record_write(data, record)
    return res


def pipeline_joint_format(res: dict) -> str:
    """The report of a joint `--check`: one row per branch step, then every failure.

    Search: format joint check report, joint release check rows and seconds.
    """
    lines = [f'check joint {res.get("repo", "")}: {res.get("default", "")} @ '
             f'{(res.get("head") or "")[:12]}']
    lines.append(f'{"branch":<28} {"step":<12} {"result":<8} {"seconds":>8}  reason')
    for row in res.get('steps') or []:
        branch = row.get('repo') or res.get('repo') or ''
        lines.append(f'{branch:<28} {row.get("step", ""):<12} {row.get("result", ""):<8} '
                     f'{float(row.get("sec") or 0):>7.2f}s  '
                     f'{row.get("detail") or row.get("reason") or ""}')
    for row in res.get('steps') or []:
        if row.get('tail'):
            lines += ['', f'{row.get("repo", "")} {row.get("step", "")}:'] + [
                '  ' + one for one in str(row['tail']).splitlines()[-20:]]
    if res.get('consent'):
        lines += ['', res['consent']]
    lines.append('CHECKED: this joint state may be released' if res.get('ok')
                 else f'NOT READY: {res.get("error", "")}')
    return '\n'.join(lines)


def pipeline_joint_next_command(record: dict, main) -> str:
    """The command that resumes a joint release, naming the same plugins again.

    Search: joint release resume command, next command after publish failure.
    """
    parts = ['cct', 'deploy_.deploy_ship', shlex.quote(str(main))]
    shared = record.get('shared') or {}
    shared_repo = str(shared.get('repo') or '')
    for one in shared.get('plugins') or []:
        folder = str(one.get('folder') or '')
        spec = str(Path(shared_repo) / folder) if folder else shared_repo
        if one.get('branch'):
            spec = f'{spec}:{one["branch"]}'
        parts.extend(['--with', shlex.quote(spec)])
    parts.append('--resume')
    return ' '.join(parts)


def pipeline_joint_publish(run) -> str:
    """Publish every installed plugin copy of a joint release; name the copies still old.

    Search: publish joint plugin copies, resume publish of old plugins.
    """
    from clacoto.pipeline_.pipeline_step_publish import _ship_publish_current  # noqa: PLC0415
    record = run.joint_record or {}
    details, failures = [], []
    for target in _joint_publish_targets(record):
        main = target['main']
        head = target['head']
        label = target['label']
        identity = deploy_plugin_identity(main)
        if not identity.get('plugin_repo'):
            details.append(f'{label}: not a plugin repo')
            continue
        key = identity['key']
        info = deploy_plugin_installed_info(main, run.claude_home)
        if not info.get('installed'):
            details.append(f'{label}: not installed')
            continue
        current = set(_ship_publish_current(main, head)) | set(target.get('extra') or ())
        target_commit = str(info.get('commit') or '')
        if target_commit and target_commit in current:
            details.append(f'{key}: already installed at {target_commit[:12]}')
            continue
        if not target_commit and info.get('version') and info.get('version') == identity.get('version'):
            details.append(f'{key}: already installed at version {info.get("version")}')
            continue
        commands = [['claude', 'plugin', 'marketplace', 'update', identity['marketplace']],
                    ['claude', 'plugin', 'update', key]]
        if run.dry_run:
            for argv in commands:
                run.res['commands'].append(shlex.join(argv))
            details.append(f'{key}: dry-run')
            continue
        failed = ''
        for argv in commands:
            done = deploy_command_run(
                argv, cwd=main, env=dict(os.environ), log=run.log,
                timeout=deploy_ship_release._ship_timeout(run.profile or {}, 'publish'))
            if done.get('timeout'):
                failed = f'{key}: {shlex.join(argv)}: {deploy_command_tail(done["out"], 1)}'
                break
            if done['rc'] != 0:
                what = 'marketplace update' if argv[2] == 'marketplace' else 'plugin update'
                failed = (f'{key}: claude plugin {what} failed (rc {done["rc"]}): '
                          f'{deploy_command_tail(done["out"], 1)}')
                break
        if not failed:
            after = deploy_plugin_installed_info(main, run.claude_home)
            if not after.get('installed'):
                failed = f'{key} is not installed after the update'
            elif after.get('commit'):
                if after['commit'] not in current:
                    failed = (f'{key} installed commit {after["commit"][:12]} is not '
                              f'the prepared commit {head[:12]}')
            elif after.get('version'):
                if identity.get('version') and after['version'] != identity['version']:
                    failed = (f'{key} installed version {after["version"]} != manifest '
                              f'{identity["version"]} after update')
            else:
                failed = f'{key} installed entry reports neither a commit nor a version'
        if failed:
            failures.append((key, failed))
            details.append(failed)
        else:
            at = after.get('commit') or after.get('version') or ''
            details.append(f'{key}: installed at {at[:12] if len(at) > 12 else at}')
    if run.dry_run:
        return '; '.join(details)
    if failures:
        names = ', '.join(key for key, _message in failures)
        message = f'publish failed; plugins still old: {names}'
        tail = '\n'.join(message for _key, message in failures)
        run.failure_row = {'detail': message, 'error': message, 'tail': tail}
        raise PipelineStop(message, tail=tail, reason='plugin_update_failed')
    deploy_ship_release._ship_after_mark(run.data_dir, run.payload, 'publish')
    return '; '.join(details)


def _joint_workers() -> int:
    try:
        value = int(config_setting_get('release.joint_workers', 4))
    except Exception:  # noqa: BLE001 — a bad setting must not stop the release
        value = 4
    return max(1, min(16, value))


def _prepared_fault(record: dict) -> str:
    """Why the prepared refs or worktrees no longer match the record, '' when they do."""
    core = record.get('core') or {}
    shared = record.get('shared') or {}
    for label, one in (('core', core), ('shared', shared)):
        repo = str(one.get('repo') or '')
        want = str(one.get('sha') or '')
        ref = str(one.get('ref') or record.get('ref') or '')
        wt = str(one.get('worktree') or '')
        got = git_ref_rev_parse(repo, ref) if repo and ref else ''
        if got != want:
            return f'{label} prepared ref {ref or "(missing)"} is {got[:12] or "(missing)"}, not {want[:12]}'
        head = git_command_ask(wt, 'rev-parse', 'HEAD') if wt and Path(wt).is_dir() else ''
        if head != want:
            return f'{label} prepared worktree is {head[:12] or "(missing)"}, not {want[:12]}'
    return ''


def _branch_rows(res: dict, repo: str) -> list:
    """Tag the rows of one branch with the repository they belong to."""
    rows = res.get('steps') or []
    for row in rows:
        row.setdefault('repo', repo)
    return rows


def _joint_failed(row: dict) -> bool:
    """Whether a row reports a failed step (pipeline rows say failed, command rows say fail)."""
    return str(row.get('result')) in ('failed', 'fail')


def _branch_failure(res: dict, repo: str, message: str):
    """Add one failure row when an unexpected branch failure left no failed row behind."""
    rows = res.get('steps') or []
    if any(_joint_failed(row) for row in rows):
        return
    deploy_command_row(res, 'branch', time.monotonic(), 'failed', message,
                       reason='branch_failed', error=message)
    rows[-1]['repo'] = repo


def _core_branch(record: dict, base_log: Path, released_plugins: list) -> dict:
    core = record['core']
    core_name = record['name']
    core_wt = Path(core['worktree'])
    core_main = Path(core['repo'])
    core_profile = deploy_integrate_profile(core_wt)
    res = {'repo': core_name, 'default': core.get('default') or '',
           'base': str(base_log), 'worktree': str(core_wt), 'subdir': '',
           'steps': [], 'notes': [], 'picked': list(core.get('picked') or []),
           'skipped': [], 'ahead': 0, 'head': core.get('sha') or '', 'log': '',
           'error': ''}
    try:
        _checks(res, core_main, core_profile, False, base_log, fast=False,
                base_repo=core_wt, base_sha=str(core.get('sha') or ''))
        _dependent(res, core_main, base_log, skip_roots=released_plugins)
        _downstream(res, core_main, core_profile, base_log)
    except Exception as bad:  # noqa: BLE001 — the branch answer is the check result
        message = str(bad) or type(bad).__name__
        _branch_failure(res, core_name, message)
        res['error'] = message
    return res


def _plugin_branch(record: dict, plugin: dict, base_log: Path) -> dict:
    shared = record['shared']
    shared_wt = Path(shared['worktree'])
    subdir = str(plugin.get('folder') or '')
    plugin_wt = (shared_wt / subdir) if subdir else shared_wt
    repo = f'{Path(str(shared.get("repo") or "shared")).name}-{subdir or "plugin"}'
    res = {'repo': repo, 'default': shared.get('default') or '',
           'base': str(base_log), 'worktree': str(shared_wt), 'subdir': subdir,
           'steps': [], 'notes': [], 'picked': list(plugin.get('picked') or []),
           'skipped': [], 'ahead': 0, 'head': str(plugin.get('commit') or ''),
           'log': '', 'error': ''}
    profile = deploy_integrate_profile(plugin_wt)
    try:
        _checks(res, plugin_wt, profile, False, base_log, fast=False,
                base_repo=Path(record['core']['worktree']),
                base_sha=str(record['core'].get('sha') or ''))
    except Exception as bad:  # noqa: BLE001 — the branch answer is the check result
        message = str(bad) or type(bad).__name__
        _branch_failure(res, repo, message)
        res['error'] = message
    return res


def _installation_branch(record: dict, ready: dict, data_dir, claude_home, folder: Path) -> dict:
    core = record['core']
    core_main = Path(core['repo'])
    core_wt = Path(core['worktree'])
    profile = deploy_integrate_profile(core_wt)
    run = JointInstallRun(main=core_main, package=core_wt, copy=core_wt,
                          data_dir=Path(data_dir), claude_home=claude_home,
                          profile=profile, folder=folder)

    def versions_step(own) -> str:
        rows = [dict(one) for one in ready.get('merged') or []]
        if not rows:
            own.pinned = 'nothing is installed on this machine'
            return own.pinned
        if _ship_pinned_consumer_conflicts(core_main, str(core.get('sha') or ''),
                                           ready.get('roots') or {}, rows):
            own.pinned = ('an installed package pins another commit of this library, '
                          'so it is not installed by itself')
            return own.pinned
        fault = (_ship_check_ranges(ready.get('range_roots') or [core_wt], rows)
                 or ready.get('locked_error'))
        if fault:
            raise PipelineStop(str(fault))
        own.release = ready['payload']
        return f'{len(rows)} packages fit together'

    steps = (
        PipelineStep('lock', 'installation', pipeline_step_lock),
        PipelineStep('versions', 'installation', versions_step),
        PipelineStep('environment', 'installation', pipeline_step_environment),
        PipelineStep('services', 'installation', pipeline_step_services),
        PipelineStep('data', 'installation', pipeline_step_data),
    )
    rows = pipeline_run(steps, run)
    repo = f'{record["name"]}-installation'
    res = {'repo': repo, 'steps': rows, 'error': '', 'log': '',
           'head': core.get('sha') or '', 'default': core.get('default') or '',
           'base': str(folder)}
    for row in rows:
        row['repo'] = repo
    failed = [row for row in rows if _joint_failed(row)]
    if failed:
        res['error'] = failed[0].get('error') or failed[0].get('detail') or ''
    return res


def _branch_call(label: str, action, bucket: dict):
    try:
        bucket[label] = action()
    except Exception as bad:  # noqa: BLE001 — every branch failure is in one report
        bucket[label] = {'repo': label, 'steps': [{
            'step': 'branch', 'result': 'failed', 'sec': 0.0,
            'detail': str(bad) or type(bad).__name__, 'reason': 'branch_failed',
            'error': str(bad) or type(bad).__name__, 'repo': label}], 'error': str(bad)}


def _joint_publish_targets(record: dict) -> list:
    """The installed plugin copies of a joint release: core first, then every shared plugin."""
    core = record.get('core') or {}
    shared = record.get('shared') or {}
    shared_wt = Path(str(shared.get('worktree') or ''))
    shared_sha = str(shared.get('sha') or '')
    targets = [{'main': Path(str(core.get('worktree') or '')),
                'head': str(core.get('sha') or ''),
                'extra': set(), 'label': str(record.get('name') or 'core')}]
    for one in shared.get('plugins') or []:
        folder = str(one.get('folder') or '')
        targets.append({'main': (shared_wt / folder) if folder else shared_wt,
                        'head': str(one.get('commit') or ''),
                        'extra': {shared_sha}, 'label': str(one.get('name') or folder)})
    return targets
