"""Publish the plugin copies after the machine runs the new release.

Search: publish plugin copy, claude plugin update, publish timeout, plugin stale.
Documentation: pipeline
"""
import os
import shlex
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_plugin import (
    _deploy_plugin_git_head,
    deploy_plugin_identity,
    deploy_plugin_installed_info,
)
from clacoto.deploy_.deploy_plugin_cache import deploy_plugin_cache_sweep
from clacoto.deploy_.deploy_command import (
    deploy_command_run,
    deploy_command_tail,
)
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def pipeline_step_publish(run) -> str:
    """Update the installed plugin copies and verify they carry this commit.

    Search: publish plugin copy, claude plugin update, publish timeout.
    """
    return _ship_publish_step(run)


def _ship_publish_skip(run, reason, detail):
    """Mark publish done for a non-dry skip and stop this step with its reason."""
    if not run.dry_run:
        deploy_ship_release._ship_after_mark(run.data_dir, run.payload, 'publish')
    raise PipelineSkip(reason, detail)


def _ship_publish_stop(run, message, reason, error=None, tail=''):
    """Stop publish with the exact row detail, error and tail of the old row."""
    run.failure_row = {'detail': message, 'error': error or message, 'tail': tail}
    raise PipelineStop(message, tail=tail, reason=reason)


def _ship_publish_step(run):
    """Update one installed plugin repo; return the detail line or stop with its reason."""
    if getattr(run, 'joint_record', None):
        from clacoto.pipeline_.pipeline_joint import pipeline_joint_publish  # noqa: PLC0415
        return pipeline_joint_publish(run)
    if run.skip_steps.get('publish'):
        reason, detail = run.skip_steps['publish']
        raise PipelineSkip(reason, detail)
    main = run.main
    if not main:
        _ship_publish_skip(
            run, 'no_repo',
            'no repository: the package copies were updated by the caller')
    identity = deploy_plugin_identity(main)
    if not identity['plugin_repo']:
        _ship_publish_skip(
            run, 'not_plugin', 'not a plugin repo (no .claude-plugin/plugin.json)')
    key = identity['key']
    info = deploy_plugin_installed_info(main, run.claude_home)
    if not info['installed']:
        _ship_publish_skip(
            run, 'not_installed',
            info['error'] or f'{key} is not installed under {info["home"]}')
    target = info['commit']
    current = _ship_publish_current(main, run.head)
    if target and target in current:
        at = target if target == run.head else _ship_publish_package_head(main, run.head)
        _ship_publish_skip(run, 'already_installed', f'{key} installed at {at[:12]}')
    if not target and info['version'] and info['version'] == identity['version']:
        _ship_publish_skip(
            run, 'already_installed', f'{key} installed at version {info["version"]}')
    commands = [['claude', 'plugin', 'marketplace', 'update', identity['marketplace']],
                ['claude', 'plugin', 'update', key]]
    if run.dry_run:
        for argv in commands:
            run.res['commands'].append(shlex.join(argv))
        raise PipelineSkip('dry-run', '; '.join(shlex.join(one) for one in commands))
    env = dict(os.environ)
    for argv in commands:
        done = deploy_command_run(
            argv, cwd=main, env=env, log=run.log,
            timeout=deploy_ship_release._ship_timeout(run.profile or {}, 'publish'))
        if done['timeout']:
            _ship_publish_stop(
                run, f'{key}: {shlex.join(argv)}: '
                f'{deploy_command_tail(done["out"], 1)}', 'publish_timeout')
        if done['rc'] != 0:
            what = 'marketplace update' if argv[2] == 'marketplace' else 'plugin update'
            message = (f'{key}: claude plugin {what} failed (rc {done["rc"]}): '
                       f'{deploy_command_tail(done["out"], 1)}')
            _ship_publish_stop(
                run, message, 'plugin_update_failed',
                error=f'{key}: claude plugin {what} failed',
                tail=deploy_command_tail(done['out']))
    after = deploy_plugin_installed_info(main, run.claude_home)
    if not after['installed']:
        _ship_publish_stop(
            run, f'{key} is not installed after the update', 'plugin_verify_failed')
    if after['commit']:
        if after['commit'] not in current:
            _ship_publish_stop(
                run, f'{key} installed commit {after["commit"][:12]} != local default '
                f'{run.head[:12]} after update', 'plugin_stale')
        detail = f'{key} installed at commit {after["commit"][:12]}'
    elif after['version']:
        if identity['version'] and after['version'] != identity['version']:
            _ship_publish_stop(
                run, f'{key} installed version {after["version"]} != manifest '
                f'{identity["version"]} after update', 'plugin_stale')
        detail = f'{key} installed at version {after["version"]}'
    else:
        _ship_publish_stop(
            run, f'{key} installed entry reports neither a commit nor a version',
            'plugin_verify_failed')
    report = deploy_plugin_cache_sweep(claude_home=after['home'], apply=False)
    if report.get('dropped'):
        detail += (f'; plugin cache has {len(report["dropped"])} old version(s) — '
                   'move them to the trash by hand: cct deploy_.deploy_plugin_cache --apply')
    deploy_ship_release._ship_after_mark(run.data_dir, run.payload, 'publish')
    return detail


def _ship_publish_current(main, head):
    """The commits that make this package current: the landed default and its last package change."""
    current = {head} if head else set()
    package_head = _ship_publish_package_head(main, head)
    if package_head:
        current.add(package_head)
    return current


def _ship_publish_package_head(main, fallback=''):
    """The last commit touching the package subfolder or root marketplace, else `fallback`."""
    try:
        found = _deploy_plugin_git_head(main)
    except Exception:  # noqa: BLE001 — a git answer failure falls back to the landed commit
        found = None
    return found or fallback
