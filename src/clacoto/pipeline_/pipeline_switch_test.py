"""Frozen behaviour of the release switch before its steps move out of deploy_ship_switch.

Search: freeze release switch rows, release switch behaviour before pipeline move.

Each case runs `deploy_ship` on the existing synthetic release fakes and compares the full
release-row list `(step, result, reason)`, the release-list result and whether `current`
moved with the values written down from the code before the move. The cases are not edited
later except for the module names of the symbols they patch.
"""
import json
import re
from pathlib import Path
from types import SimpleNamespace
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.pipeline_.pipeline_switch_time as switch_time
import clacoto.pipeline_.pipeline_step_manifest as dlist
import clacoto.pipeline_.pipeline_step_publish as dpublish
import clacoto.pipeline_.pipeline_step_switch as dswitch
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_service as dsvc
import clacoto.deploy_.deploy_service_apply as dapply
import clacoto.deploy_.deploy_service_live as dlive
import clacoto.deploy_.deploy_service_snapshot as dsnap
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403


_EXPECTED = {
    'clean_release': [{'ok': True, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['live_check', 'ok', ''], ['publish', 'skipped', 'not_plugin'], ['cleanup', 'ok', '']], 'result': 'live', 'moved': True}],
    'build_fails': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'failed', 'build_failed']], 'result': 'failed', 'moved': False}],
    'build_times_out': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'failed', 'build_timeout']], 'result': 'failed', 'moved': False}],
    'check_fails': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'failed', 'check_failed']], 'result': 'failed', 'moved': False}],
    'snapshot_fails': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'failed', 'check_failed']], 'result': 'failed', 'moved': False}],
    'previous_generation_missing': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'failed', 'previous_missing']], 'result': 'failed', 'moved': False}],
    'lock_replaced': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'failed', 'lock_replaced']], 'result': 'failed', 'moved': False}],
    'switch_fails': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'failed', 'switch_failed']], 'result': 'failed', 'moved': False}],
    'switch_late': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'failed', 'switch_timeout'], ['rollback', 'ok', 'rolled_back']], 'result': 'rolled_back', 'moved': False}],
    'restart_fails': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'failed', 'restart_failed'], ['rollback', 'ok', 'rolled_back']], 'result': 'rolled_back', 'moved': False}],
    'live_check_red': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['live_check', 'failed', 'live_check_red'], ['rollback', 'ok', 'rolled_back']], 'result': 'rolled_back', 'moved': False}],
    'publish_fails_then_resume': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['live_check', 'ok', ''], ['publish', 'failed', 'plugin_update_failed']], 'result': 'checked', 'moved': True}, {'ok': True, 'rows': [['release_list', 'skipped', 'resume_after_switch'], ['build', 'skipped', 'resume_after_switch'], ['check', 'skipped', 'resume_after_switch'], ['switch', 'skipped', 'resume_after_switch'], ['restart', 'skipped', 'already_done'], ['live_check', 'skipped', 'already_done'], ['publish', 'ok', ''], ['cleanup', 'ok', '']], 'result': 'live', 'moved': False}],
    'killed_after_restart_then_resume': [{'ok': False, 'rows': [], 'result': 'checked', 'moved': True}, {'ok': True, 'rows': [['release_list', 'skipped', 'resume_after_switch'], ['build', 'skipped', 'resume_after_switch'], ['check', 'skipped', 'resume_after_switch'], ['switch', 'skipped', 'resume_after_switch'], ['restart', 'skipped', 'already_done'], ['live_check', 'ok', ''], ['publish', 'skipped', 'not_plugin'], ['cleanup', 'ok', '']], 'result': 'live', 'moved': False}],
    'already_live': [{'ok': True, 'rows': [['release_list', 'skipped', 'already_live'], ['build', 'skipped', 'already_live'], ['check', 'skipped', 'already_live'], ['switch', 'skipped', 'already_live'], ['restart', 'skipped', 'already_done'], ['live_check', 'skipped', 'already_done'], ['publish', 'skipped', 'already_done'], ['cleanup', 'ok', '']], 'result': 'live', 'moved': False}],
    'dry_run': [{'ok': True, 'rows': [['release_list', 'skipped', 'dry-run'], ['build', 'skipped', 'dry-run'], ['check', 'skipped', 'dry-run'], ['switch', 'skipped', 'dry-run'], ['restart', 'skipped', 'dry-run'], ['live_check', 'skipped', 'dry-run'], ['publish', 'skipped', 'not_plugin']], 'result': '', 'moved': False}],
    'pinned_library_skip': [{'ok': True, 'rows': [], 'result': '', 'moved': False}],
    'rollback_impossible': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['live_check', 'failed', 'live_check_red'], ['rollback', 'failed', 'rollback_unavailable']], 'result': 'failed', 'moved': True}],
    'rollback_switch_fails': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['live_check', 'failed', 'live_check_red'], ['rollback', 'failed', 'rollback_failed']], 'result': 'failed', 'moved': True}],
    'restore_after_rollback_fails': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['live_check', 'failed', 'live_check_red'], ['rollback', 'ok', 'rolled_back'], ['rollback_restore', 'failed', 'rollback_restore_failed']], 'result': 'rolled_back', 'moved': False}],
    'may_not_restart_service': [{'ok': True, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'ok', ''], ['live_check', 'ok', ''], ['publish', 'skipped', 'not_plugin'], ['cleanup', 'ok', '']], 'result': 'live', 'moved': True}],
}


@pytest.mark.parametrize('name', list(_EXPECTED))
def test_the_release_rows_are_frozen(name, tmp_path, monkeypatch):
    """One frozen release case keeps its rows, release result and current link movement."""
    got = _CASES[name](tmp_path, monkeypatch)
    assert got == _EXPECTED[name], f'{name}: {got!r}'


# Expected values for the reviewed behaviours, each measured on the old
# `deploy_ship_switch` in a worktree of origin/master before the fix.
_EXPECTED_FULL = {
    'crash_list': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['release', 'failed', 'release_error']], 'error': 'boom in list', 'tail': 'RuntimeError: boom in list', 'next': '', 'commands': [], 'result': 'planned', 'moved': False}],
    'crash_build': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['release', 'failed', 'release_error']], 'error': 'boom in build', 'tail': 'RuntimeError: boom in build', 'next': '', 'commands': [], 'result': 'planned', 'moved': False}],
    'crash_check': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['release', 'failed', 'release_error']], 'error': 'boom in check', 'tail': 'RuntimeError: boom in check', 'next': '', 'commands': [], 'result': 'built', 'moved': False}],
    'crash_switch': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['release', 'failed', 'release_error']], 'error': 'boom in switch', 'tail': 'RuntimeError: boom in switch', 'next': '', 'commands': [], 'result': 'checked', 'moved': True}],
    'crash_restart': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['release', 'failed', 'release_error']], 'error': 'boom in restart', 'tail': 'RuntimeError: boom in restart', 'next': '', 'commands': [], 'result': 'checked', 'moved': True}],
    'crash_live': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['release', 'failed', 'release_error']], 'error': 'boom in live', 'tail': 'RuntimeError: boom in live', 'next': '', 'commands': [], 'result': 'checked', 'moved': True}],
    'crash_publish': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['live_check', 'ok', ''], ['release', 'failed', 'release_error']], 'error': 'boom in publish', 'tail': 'RuntimeError: boom in publish', 'next': '', 'commands': [], 'result': 'checked', 'moved': True}],
    'cleanup_not_dict': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['live_check', 'ok', ''], ['publish', 'skipped', 'not_plugin'], ['release', 'failed', 'release_error']], 'error': "'str' object has no attribute 'get'", 'tail': "AttributeError: 'str' object has no attribute 'get'", 'next': '', 'commands': [], 'result': 'live', 'moved': True}],
    'cleanup_kill': [{'ok': False, 'rows': [], 'result': 'live', 'moved': True}],
    'dry_range': [{'ok': False, 'rows': [['release_list', 'skipped', 'dry-run'], ['build', 'failed', 'range_excluded']], 'error': 'range fault: package needs 9.9.9', 'tail': '', 'next': '', 'commands': ['# write release list <release>'], 'result': '', 'moved': False}],
    'no_previous': [{'ok': False, 'rows': [['release_list', 'ok', ''], ['build', 'ok', ''], ['check', 'ok', ''], ['switch', 'ok', ''], ['restart', 'skipped', 'not_declared'], ['live_check', 'failed', 'live_check_red'], ['rollback', 'failed', 'rollback_unavailable']], 'error': 'rollback impossible: there is no previous release (post-switch step failed)', 'tail': '', 'next': '', 'commands': [], 'result': 'failed', 'moved': True}],
}


@pytest.mark.parametrize('name', list(_EXPECTED_FULL))
def test_the_release_full_answer_is_frozen(name, tmp_path, monkeypatch):
    """One reviewed release case keeps its whole answer: rows, error, tail, next and commands."""
    got = _CASES_FULL[name](tmp_path, monkeypatch)
    assert got == _EXPECTED_FULL[name], f'{name}: {got!r}'


def _world(tmp_path, monkeypatch, plugin=False, records=None, name='demo'):
    repo, _remote = _make_repo(tmp_path, name=name, plugin=plugin)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tmp_path / 'tools.log'))
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    if plugin:
        _registry(claude, f'{name}@{name}', _git(repo, 'rev-parse', 'master'), '0.9.0')
    if records is not None:
        _patch_service_discover(monkeypatch, records)
    def go(**kwargs):
        return ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                              claude_home=claude, **kwargs)
    return repo, claude, go


def _bump(repo, version='0.2.0'):
    _bump_core_version(repo, new=version)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', f'version {version}')
    _git(repo, 'push', '-q', 'origin', 'master')


def _observe(res, data, before):
    payload_result = ''
    path = str((res.get('release') or {}).get('path') or '')
    if path and Path(path).is_file():
        try:
            payload_result = json.loads(Path(path).read_text(encoding='utf-8')).get('result', '')
        except (OSError, ValueError):
            payload_result = 'unreadable'
    after = ds._ship_current_stamp(data)
    return {
        'ok': bool(res.get('ok')),
        'rows': [[one['step'], one['result'], one['reason']] for one in res['steps']
                 if one['step'] in ('release_list', 'build', 'check', 'switch', 'restart',
                                    'live_check', 'publish', 'cleanup', 'rollback',
                                    'rollback_restore', 'lock', 'release')],
        'result': payload_result,
        'moved': after != before,
    }


def _both(tmp_path, monkeypatch, plugin=False, records=None):
    repo, claude, go = _world(tmp_path, monkeypatch, plugin=plugin, records=records)
    data = ds._ship_data_dir('', claude)
    first_before = ds._ship_current_stamp(data)
    first = _observe(go(), data, first_before)
    return repo, claude, go, data, first


def _case_clean_release(tmp_path, monkeypatch):
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_build_fails(tmp_path, monkeypatch):
    _FAKE_RELEASE_FLAGS['build_fail'] = True
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_build_times_out(tmp_path, monkeypatch):
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    old_build = dl.claude_plugin_venv_release_build
    clock = {'now': 0.0}
    def slow_build(data, payload, timeout=None):
        got = old_build(data, payload, timeout=timeout)
        clock['now'] += dl.DEPLOY_SHIP_BUILD_TIMEOUT + 1
        return got
    monkeypatch.setattr(switch_time, 'time', SimpleNamespace(
        monotonic=lambda: clock['now'],
        sleep=lambda seconds: clock.__setitem__('now', clock['now'] + seconds)))
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build', slow_build)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_check_fails(tmp_path, monkeypatch):
    _FAKE_RELEASE_FLAGS['probe_red'] = True
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_snapshot_fails(tmp_path, monkeypatch):
    repo, claude, go = _world(tmp_path, monkeypatch, records=[_service_record('demo')])
    units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    units.mkdir(parents=True, exist_ok=True)
    (units / 'demo.service').symlink_to('/dev/null')
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_previous_generation_missing(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    old = ds._ship_current_stamp(data)
    old_dir = data / 'venvs' / old
    old_dir.rename(tmp_path / 'hidden-generation')
    _bump(repo)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_lock_replaced(tmp_path, monkeypatch):
    def still(*args, **kwargs):
        return 'the lock file was replaced by another process'
    monkeypatch.setattr(dswitch, '_ship_release_lock_still', still)
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_switch_fails(tmp_path, monkeypatch):
    _FAKE_RELEASE_FLAGS['switch_fail'] = True
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_switch_late(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    _bump(repo)
    clock = {'now': 0.0}
    monkeypatch.setattr(switch_time, 'time', SimpleNamespace(
        monotonic=lambda: clock['now'],
        sleep=lambda seconds: clock.__setitem__('now', clock['now'] + seconds)))
    real = dl.claude_plugin_venv_release_switch
    def slow(data_dir, stamp):
        got = real(data_dir, stamp)
        clock['now'] += dl.DEPLOY_SHIP_TIMEOUTS['switch'] + 1
        return got
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_switch', slow)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_restart_fails(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch, records=[_service_record('demo')])
    _bump(repo)
    monkeypatch.setenv('FAKE_SYSTEMD_SAME_PROCESS', '1')
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_live_check_red(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    _bump(repo)
    _FAKE_RELEASE_FLAGS['live_red'] = True
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_publish_fails_then_resume(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch, plugin=True)
    _bump(repo)
    monkeypatch.setenv('FAKE_CLAUDE_FAIL', '1')
    before = ds._ship_current_stamp(data)
    failed = _observe(go(), data, before)
    monkeypatch.delenv('FAKE_CLAUDE_FAIL', raising=False)
    before2 = ds._ship_current_stamp(data)
    resumed = _observe(go(resume=True), data, before2)
    return [failed, resumed]


def _case_killed_after_restart_then_resume(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch, records=[_service_record('demo')])
    _bump(repo)
    real = dlive._ship_service_live
    class Dead(BaseException):
        pass
    def die(*args, **kwargs):
        raise Dead()
    monkeypatch.setattr(dlive, '_ship_service_live', die)
    before = ds._ship_current_stamp(data)
    with pytest.raises(Dead):
        go()
    killed_path = max((data / 'releases').glob('*.json'), key=lambda one: one.stat().st_mtime)
    killed = {'ok': False, 'rows': [],
              'result': json.loads(killed_path.read_text(encoding='utf-8')).get('result', ''),
              'moved': ds._ship_current_stamp(data) != before}
    monkeypatch.setattr(dlive, '_ship_service_live', real)
    before2 = ds._ship_current_stamp(data)
    resumed = _observe(go(resume=True), data, before2)
    return [killed, resumed]

def _case_already_live(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_dry_run(tmp_path, monkeypatch):
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe(go(dry_run=True), data, before)]


def _case_pinned_library_skip(tmp_path, monkeypatch):
    library, library_remote = _make_repo(tmp_path, name='clacoto')
    old = _git(library, 'rev-parse', 'master')
    consumer, _consumer_remote = _make_consumer(
        tmp_path, name='consumer', old=old, base_url=str(library_remote))
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'consumer@consumer',
                        _git(consumer, 'rev-parse', 'master'), '1.0.0', consumer)
    _fake_bins(tmp_path, monkeypatch)
    path = library / 'pyproject.toml'
    path.write_text(path.read_text(encoding='utf-8').replace(
        'version = "0.1.0"', 'version = "0.2.0"'), encoding='utf-8')
    _git(library, 'add', '-A')
    _git(library, 'commit', '-qm', 'bump')
    _git(library, 'push', '-q', 'origin', 'master')
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    res = ds.deploy_ship(library, update=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)
    return [_observe(res, data, before)]

def _case_rollback_impossible(tmp_path, monkeypatch):
    _FAKE_RELEASE_FLAGS['live_red'] = True
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_rollback_switch_fails(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    _bump(repo)
    real = dl.claude_plugin_venv_release_switch
    calls = {'n': 0}
    def switch(data_dir, stamp):
        calls['n'] += 1
        if calls['n'] == 2:
            return {'ok': False, 'error': 'rollback switch red'}
        return real(data_dir, stamp)
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_switch', switch)
    _FAKE_RELEASE_FLAGS['live_red'] = True
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_restore_after_rollback_fails(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    _bump(repo)
    monkeypatch.setattr(dsnap, '_ship_service_restore_snapshot',
                        lambda *args, **kwargs: 'restore of demo.service failed')
    _FAKE_RELEASE_FLAGS['live_red'] = True
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _case_may_not_restart_service(tmp_path, monkeypatch):
    repo, claude, go = _world(tmp_path, monkeypatch,
                              records=[_service_record('demo', may_restart=False)])
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe(go(), data, before)]


def _observe_full(res, data, before):
    """The whole release answer: rows, error, tail, next, commands, file result, movement."""
    observed = _observe(res, data, before)
    observed.update({
        'error': res.get('error', ''),
        'tail': res.get('tail', ''),
        'next': res.get('next', ''),
        'commands': [re.sub(r'^# write release list .*', '# write release list <release>', one)
                     for one in res.get('commands', [])],
    })
    return {key: observed[key] for key in
            ('ok', 'rows', 'error', 'tail', 'next', 'commands', 'result', 'moved')}


def _timeout_crash(monkeypatch, kind, message):
    """Make `_ship_timeout` raise for one kind, so the step crashes instead of stopping."""
    real = dl._ship_timeout
    def timeout(profile, which):
        if which == kind:
            raise RuntimeError(message)
        return real(profile, which)
    monkeypatch.setattr(dl, '_ship_timeout', timeout)


def _case_crash_list(tmp_path, monkeypatch):
    monkeypatch.setattr(dlist, '_ship_check_ranges',
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('boom in list')))
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(), data, before)]


def _case_crash_build(tmp_path, monkeypatch):
    _timeout_crash(monkeypatch, 'build', 'boom in build')
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(), data, before)]


def _case_crash_check(tmp_path, monkeypatch):
    _timeout_crash(monkeypatch, 'check', 'boom in check')
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(), data, before)]


def _case_crash_switch(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    _bump(repo)
    _timeout_crash(monkeypatch, 'switch', 'boom in switch')
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(), data, before)]


def _case_crash_restart(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    _bump(repo)
    monkeypatch.setattr(dapply, '_ship_service_apply',
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('boom in restart')))
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(), data, before)]


def _case_crash_live(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    _bump(repo)
    monkeypatch.setattr(dlive, '_ship_service_live',
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('boom in live')))
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(), data, before)]


def _case_crash_publish(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch, plugin=True)
    _bump(repo)
    monkeypatch.setattr(dpublish, 'deploy_plugin_installed_info',
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('boom in publish')))
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(), data, before)]


def _case_cleanup_not_dict(tmp_path, monkeypatch):
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_cleanup',
                        lambda *args, **kwargs: 'not-a-dict')
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(), data, before)]


def _case_cleanup_kill(tmp_path, monkeypatch):
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    class Dead(BaseException):
        pass
    def cleanup(*args, **kwargs):
        raise Dead()
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_cleanup', cleanup)
    before = ds._ship_current_stamp(data)
    with pytest.raises(Dead):
        go()
    killed_path = max((data / 'releases').glob('*.json'), key=lambda one: one.stat().st_mtime)
    return [{'ok': False, 'rows': [],
             'result': json.loads(killed_path.read_text(encoding='utf-8')).get('result', ''),
             'moved': ds._ship_current_stamp(data) != before}]


def _case_dry_range(tmp_path, monkeypatch):
    monkeypatch.setattr(dlist, '_ship_check_ranges',
                        lambda *args, **kwargs: 'range fault: package needs 9.9.9')
    repo, claude, go = _world(tmp_path, monkeypatch)
    data = ds._ship_data_dir('', claude)
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(dry_run=True), data, before)]


def _case_no_previous(tmp_path, monkeypatch):
    repo, claude, go, data, _first = _both(tmp_path, monkeypatch)
    link = data / 'venvs' / 'current'
    if link.is_symlink() or link.exists():
        link.unlink()
    _bump(repo)
    _FAKE_RELEASE_FLAGS['live_red'] = True
    before = ds._ship_current_stamp(data)
    return [_observe_full(go(), data, before)]


_CASES_FULL = {
    'crash_list': _case_crash_list,
    'crash_build': _case_crash_build,
    'crash_check': _case_crash_check,
    'crash_switch': _case_crash_switch,
    'crash_restart': _case_crash_restart,
    'crash_live': _case_crash_live,
    'crash_publish': _case_crash_publish,
    'cleanup_not_dict': _case_cleanup_not_dict,
    'cleanup_kill': _case_cleanup_kill,
    'dry_range': _case_dry_range,
    'no_previous': _case_no_previous,
}


_CASES = {
    'clean_release': _case_clean_release,
    'build_fails': _case_build_fails,
    'build_times_out': _case_build_times_out,
    'check_fails': _case_check_fails,
    'snapshot_fails': _case_snapshot_fails,
    'previous_generation_missing': _case_previous_generation_missing,
    'lock_replaced': _case_lock_replaced,
    'switch_fails': _case_switch_fails,
    'switch_late': _case_switch_late,
    'restart_fails': _case_restart_fails,
    'live_check_red': _case_live_check_red,
    'publish_fails_then_resume': _case_publish_fails_then_resume,
    'killed_after_restart_then_resume': _case_killed_after_restart_then_resume,
    'already_live': _case_already_live,
    'dry_run': _case_dry_run,
    'pinned_library_skip': _case_pinned_library_skip,
    'rollback_impossible': _case_rollback_impossible,
    'rollback_switch_fails': _case_rollback_switch_fails,
    'restore_after_rollback_fails': _case_restore_after_rollback_fails,
    'may_not_restart_service': _case_may_not_restart_service,
}
