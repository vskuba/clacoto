"""Tests for `deploy_ship_switch`: build, check, switch, services, rollback and real releases."""
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.pipeline_.pipeline_step_restart as drestart
import clacoto.pipeline_.pipeline_step_publish as dpublish
import clacoto.pipeline_.pipeline_step_switch as dswitch
import clacoto.pipeline_.pipeline_switch_time as switch_time
import clacoto.deploy_.deploy_service_apply as dapply
import clacoto.deploy_.deploy_service_live as dlive
import clacoto.deploy_.deploy_service_snapshot as dsnap
import clacoto.deploy_.deploy_service as dsvc
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_ship_pins as dp
from claude_plugin import claude_plugin_venv
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403


def test_declared_services_are_checked_and_only_permitted_ones_restart(tmp_path, monkeypatch):
    """Records are installed; a may_restart=false service is reported as still old."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    claude = tmp_path / 'claude'
    tool_log = tmp_path / 'fake-tools.log'
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tool_log))
    _fake_bins(tmp_path, monkeypatch)
    records = [_service_record('old', may_restart=False),
               _service_record('new', command='new-serve', may_restart=True)]
    _patch_service_discover(monkeypatch, records)

    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert res['ok'], res['error']
    restart = _row(res, 'restart')
    assert 'still old (may not restart): old.service' in restart['detail']
    text = tool_log.read_text(encoding='utf-8') if tool_log.exists() else ''
    assert 'restart new.service' in text
    assert 'restart old.service' not in text
    assert 'hidden.service' not in text
    units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    assert (units / 'new.service').is_file()
    assert (units / 'old.service').is_file()


def test_build_overrun_names_the_build_step_and_marks_the_list_failed(tmp_path, monkeypatch):
    """A builder whose fake clock jumps past the limit fails build and records the reason."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    claude = tmp_path / 'claude'
    old_build = dl.claude_plugin_venv_release_build
    clock = {'now': 0.0}

    def slow_build(data, payload, timeout=None):
        got = old_build(data, payload, timeout=timeout)
        clock['now'] += dl.DEPLOY_SHIP_BUILD_TIMEOUT + 1
        return got

    monkeypatch.setattr(switch_time, 'time', SimpleNamespace(
        monotonic=lambda: clock['now'], sleep=lambda seconds: clock.__setitem__(
            'now', clock['now'] + seconds)))
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build', slow_build)
    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert not res['ok']
    row = _row(res, 'build')
    assert row['result'] == 'failed' and row['reason'] == 'build_timeout'
    assert 'build timed out' in row['detail']
    payload = json.loads(next((Path(res['data_dir']) / 'releases').glob('*.json')).read_text(
        encoding='utf-8'))
    assert payload['result'] == 'failed' and 'build timed out' in payload['reason']


def test_service_restart_overrun_names_the_restart_step(tmp_path, monkeypatch):
    """A restart timeout from the systemctl seam fails restart with the step's name."""
    repo, _remote = _make_repo(tmp_path)
    _feature(repo)
    claude = tmp_path / 'claude'
    _fake_bins(tmp_path, monkeypatch)
    _patch_service_discover(monkeypatch, [_service_record(
        'slow', command='slow-serve', may_restart=True)])
    calls = []
    real_run = dsnap._ship_systemctl_run

    def fake_run(res, log, main, argv, timeout):
        calls.append((argv, timeout))
        if argv[:3] == ['systemctl', '--user', 'restart']:
            return f'systemctl --user restart slow.service timed out after {timeout:g} s'
        return real_run(res, log, main, argv, timeout)

    monkeypatch.setattr(dsnap, '_ship_systemctl_run', fake_run)
    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert not res['ok']
    row = _row(res, 'restart')
    assert row['result'] == 'failed' and row['reason'] == 'restart_timeout'
    assert 'restart of slow.service timed out' in row['detail']
    assert calls == [(['systemctl', '--user', 'restart', 'slow.service'], 30.0)]


def test_plugin_copies_update_after_switch_and_never_after_a_failed_switch(tmp_path, monkeypatch):
    """Step order is build/check/switch/publish; a failed switch publishes no plugin copy."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    old = _git(repo, 'rev-parse', 'master')
    claude = tmp_path / 'claude'
    _registry(claude, 'demo@demo', old, '0.9.0')
    tool_log = tmp_path / 'fake-tools.log'
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tool_log))
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    _fake_bins(tmp_path, monkeypatch)

    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert res['ok'], res['error']
    names = [one['step'] for one in res['steps']]
    assert names.index('build') < names.index('check') < names.index('switch')
    assert names.index('switch') < names.index('publish')
    assert 'claude plugin update demo@demo' in tool_log.read_text(encoding='utf-8')

    other_repo, _other_remote = _make_repo(tmp_path, name='other', plugin=True)
    _feature(other_repo)
    other_old = _git(other_repo, 'rev-parse', 'master')
    other_claude = tmp_path / 'other-claude'
    _registry(other_claude, 'other@other', other_old, '0.9.0')
    other_log = tmp_path / 'other-tools.log'
    monkeypatch.setenv('FAKE_TOOL_LOG', str(other_log))
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(other_repo))
    _FAKE_RELEASE_FLAGS['switch_fail'] = True
    failed = ds.deploy_ship(other_repo, ['feature'], push=True,
                            worktree_root=tmp_path / 'other-base',
                            claude_home=other_claude)

    assert not failed['ok']
    assert _row(failed, 'switch')['result'] == 'failed'
    text = other_log.read_text(encoding='utf-8') if other_log.exists() else ''
    assert 'plugin update' not in text


def test_resume_after_switch_reads_the_link_and_continues_without_rebuilding(tmp_path, monkeypatch):
    """current already on a checked list: skip list/build/check/switch, finish publish/restart/check."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    path = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', path.read_text(encoding='utf-8'), 'second version')
    _git(repo, 'push', '-q', 'origin', 'master')
    head = _git(repo, 'rev-parse', 'master')
    data = Path(first['data_dir'])
    base = ds._ship_current_release(data)
    target = ds._ship_package_rows(repo, head, update=True, claude_home=claude)
    packages = ds._ship_release_merge(base['packages'], target)
    stamp = ds._ship_release_stamp(packages, {}, ds._ship_core_version(packages))
    release_path = data / 'releases' / f'{stamp}.json'
    payload = ds._ship_new_release(stamp, packages, {}, release_path)
    ds._ship_release_mark(data, payload, 'checked', '')
    venvs = data / 'venvs'
    runtime = venvs / stamp / 'bin'
    runtime.mkdir(parents=True, exist_ok=True)
    python = runtime / 'python'
    python.write_text('#!/bin/sh\necho \'{"records": [], "errors": []}\'\nexit 0\n',
                      encoding='utf-8')
    python.chmod(0o755)
    temp = venvs / '.current-resume-test'
    if temp.exists() or temp.is_symlink():
        temp.unlink()
    os.symlink(stamp, temp)
    os.replace(temp, venvs / 'current')
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_build',
                        lambda *args, **kw: (_ for _ in ()).throw(AssertionError('no rebuild')))
    monkeypatch.setattr(dl, 'claude_plugin_venv_release_switch',
                        lambda *args, **kw: (_ for _ in ()).throw(AssertionError('no switch')))
    again = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)

    assert again['ok'], again['error']
    for step in ('release_list', 'build', 'check', 'switch'):
        assert _row(again, step)['reason'] == 'resume_after_switch'
    assert _row(again, 'publish')['result'] == 'skipped'
    current = json.loads(release_path.read_text(encoding='utf-8'))
    assert current['result'] == 'live'
    assert [one['result'] for one in current['journal']][-2:] == ['checked', 'live']
    assert ds._ship_current_stamp(data) == stamp


def test_red_live_check_switches_back_to_the_previous_release(tmp_path, monkeypatch):
    """A red after-switch check rolls current back, keeps the failed env and marks it rolled_back."""
    repo, _remote = _make_repo(tmp_path)
    claude = tmp_path / 'claude'
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = ds._ship_current_stamp(data)
    path = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', path.read_text(encoding='utf-8'), 'second version')
    _git(repo, 'push', '-q', 'origin', 'master')
    head = _git(repo, 'rev-parse', 'master')
    _FAKE_RELEASE_FLAGS['live_red'] = True
    failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert not failed['ok']
    assert _row(failed, 'live_check')['result'] == 'failed'
    assert ds._ship_current_stamp(data) == old_stamp
    new_stamp = next(stamp for stamp in (failed['release']['stamp'],)
                     if stamp != old_stamp)
    assert (data / 'venvs' / new_stamp).is_dir()
    payload = json.loads((data / 'releases' / f'{new_stamp}.json').read_text(encoding='utf-8'))
    assert payload['result'] == 'rolled_back'
    assert 'rolled back' in payload['reason']
    assert _row(failed, 'rollback')['reason'] == 'rolled_back'
    assert _git(repo, 'rev-parse', 'master') == head


def test_every_step_row_appears_once_in_success_failed_build_and_rollback(tmp_path, monkeypatch):
    """The row helper is the one append place: no run duplicates a step."""
    success_repo, _ = _make_repo(tmp_path, name='success')
    _feature(success_repo)
    success = ds.deploy_ship(success_repo, ['feature'], push=True,
                             worktree_root=tmp_path / 'success-base',
                             claude_home=tmp_path / 'success-claude')
    assert success['ok'], success['error']

    failed_repo, _ = _make_repo(tmp_path, name='failed')
    _feature(failed_repo)
    _FAKE_RELEASE_FLAGS['build_fail'] = True
    failed = ds.deploy_ship(failed_repo, ['feature'], push=True,
                            worktree_root=tmp_path / 'failed-base',
                            claude_home=tmp_path / 'failed-claude')
    _FAKE_RELEASE_FLAGS['build_fail'] = False
    assert not failed['ok']

    rollback_repo, _ = _make_repo(tmp_path, name='rollback')
    rollback_claude = tmp_path / 'rollback-claude'
    first = ds.deploy_ship(rollback_repo, update=True, worktree_root=tmp_path / 'rollback-base',
                           claude_home=rollback_claude)
    assert first['ok'], first['error']
    path = rollback_repo / 'pyproject.toml'
    _bump_core_version(rollback_repo)
    _commit(rollback_repo, 'pyproject.toml', path.read_text(encoding='utf-8'), 'second version')
    _git(rollback_repo, 'push', '-q', 'origin', 'master')
    _FAKE_RELEASE_FLAGS['live_red'] = True
    rolled = ds.deploy_ship(rollback_repo, update=True,
                            worktree_root=tmp_path / 'rollback-base',
                            claude_home=rollback_claude)
    assert not rolled['ok']

    for label, result in (('success', success), ('failed build', failed), ('rollback', rolled)):
        names = [one['step'] for one in result['steps']]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        assert not duplicates, f'{label}: duplicate steps {duplicates}: {names}'
    assert _row(success, 'push')['result'] == 'ok'
    assert _row(failed, 'build')['result'] == 'failed'
    assert _row(rolled, 'rollback')['result'] == 'ok'


def test_rollback_names_the_old_plugin_copy_and_the_old_environment(tmp_path, monkeypatch):
    """Publish goes last: a red live check rolls back before any copy moves, so the copy stays old."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    claude = tmp_path / 'claude'
    _registry(claude, 'demo@demo', '0' * 40, '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tmp_path / 'tool.log'))
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = ds._ship_current_stamp(data)
    old_head = _git(repo, 'rev-parse', 'master')

    path = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', path.read_text(encoding='utf-8'), 'second version')
    _git(repo, 'push', '-q', 'origin', 'master')
    head = _git(repo, 'rev-parse', 'master')
    assert head != old_head
    _FAKE_RELEASE_FLAGS['live_red'] = True
    failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)
    assert not failed['ok']
    assert ds._ship_current_stamp(data) == old_stamp
    assert not any(one['step'] == 'publish' for one in failed['steps'])
    info = ds.deploy_plugin_installed_info(repo, claude)
    assert info['commit'] == old_head
    assert info['version'] == '1.0.0'
    row = _row(failed, 'rollback')
    for bit in ('demo@demo', '1.0.0', old_head[:12], old_stamp):
        assert bit in row['detail']
    text = ds.deploy_ship_format(failed)
    for bit in ('demo@demo', '1.0.0', old_stamp):
        assert bit in text


def test_real_release_first_release_builds_and_switches(tmp_path, monkeypatch):
    """First release: real builder builds beside, real switch moves current, list is live."""
    repo, _remote = _make_release_repo(tmp_path)
    claude = tmp_path / 'claude'
    _use_real_release_env(monkeypatch)
    res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                         claude_home=claude)

    assert res['ok'], res['error']
    data = Path(res['data_dir'])
    stamp = res['release']['stamp']
    assert _row(res, 'build')['result'] == 'ok'
    assert _row(res, 'switch')['result'] == 'ok'
    assert ds._ship_current_stamp(data) == stamp
    payload = json.loads((data / 'releases' / f'{stamp}.json').read_text(encoding='utf-8'))
    assert payload['result'] == 'live'
    done = subprocess.run([str(data / 'venvs' / 'current' / 'bin' / 'python'), '-c',
                           'import importlib.metadata as m, clacoto, clacoto_tools; '
                           'print(m.version("clacoto"))'],
                          capture_output=True, text=True, timeout=60,
                          env={**os.environ, 'PYTHONPATH': ''})
    assert done.returncode == 0 and done.stdout.strip() == '0.1.0', done.stderr


def test_real_release_one_package_changes_others_keep_versions(tmp_path, monkeypatch):
    """An ordinary release bumps the core and leaves the installed extension at its version."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_release_package(
        tmp_path / 'ext', 'ext', '1.0.0')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    old_stamp = first['release']['stamp']

    pyproject = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', pyproject.read_text(encoding='utf-8'), 'bump core')
    _git(repo, 'push', '-q', 'origin', 'master')
    second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert second['ok'], second['error']
    assert second['release']['stamp'] != old_stamp
    packages = {one['name']: one['version'] for one in second['release']['packages']}
    assert packages['clacoto'] == '0.2.0' and packages['ext'] == '1.0.0'
    data = Path(second['data_dir'])
    done = subprocess.run([str(data / 'venvs' / 'current' / 'bin' / 'python'), '-c',
                           'import importlib.metadata as m; '
                           'print(m.version("clacoto"), m.version("ext"))'],
                          capture_output=True, text=True, timeout=60,
                          env={**os.environ, 'PYTHONPATH': ''})
    assert done.returncode == 0 and done.stdout.strip() == '0.2.0 1.0.0', done.stderr


def test_real_release_build_failure_keeps_current(tmp_path, monkeypatch):
    """A red build of a new package list leaves current and the old generation untouched."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_release_package(
        tmp_path / 'ext', 'ext', '1.0.0')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    _add_registry_entry(claude, 'ext@ext', '0' * 40, '1.0.0', extension)
    failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert not failed['ok']
    assert _row(failed, 'build')['result'] == 'failed'
    assert ds._ship_current_stamp(data) == old_stamp
    assert (data / 'venvs' / old_stamp).is_dir()
    new_stamp = failed['release']['stamp']
    assert new_stamp != old_stamp and not (data / 'venvs' / new_stamp).exists()


def test_real_release_red_check_before_switch_keeps_current(tmp_path, monkeypatch):
    """A service spare-port check stops before switch; current stays on the old env."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_service_package(
        tmp_path / 'ext', 'ext', '1.0.0')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    pyproject = extension / 'pyproject.toml'
    pyproject.write_text(pyproject.read_text(encoding='utf-8').replace(
        'version = "1.0.0"', 'version = "1.0.1"'), encoding='utf-8')
    service = extension / 'ext' / 'service_' / 'service.py'
    text = service.read_text(encoding='utf-8')
    service.write_text(text.replace('VERSION = "1.0.0"', 'VERSION = "0.0.0"')
                           .replace('port=0, health=""', 'port=18765, health="/health"'),
                       encoding='utf-8')
    _git(extension, 'add', '-A')
    _git(extension, 'commit', '-qm', 'red service version')
    _git(extension, 'push', '-q', 'origin', 'master')
    new_head = _git(extension, 'rev-parse', 'HEAD')
    _add_registry_entry(claude, 'ext@ext', new_head, '1.0.1', extension)
    failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert not failed['ok']
    assert _row(failed, 'check')['result'] == 'failed'
    assert _row(failed, 'check')['reason'] == 'check_failed'
    assert 'version' in _row(failed, 'check')['detail']
    assert 'switch' not in [one['step'] for one in failed['steps']]
    assert ds._ship_current_stamp(data) == old_stamp


def test_real_release_first_release_from_old_generation_without_list_rolls_back(
        tmp_path, monkeypatch):
    """Proof nine: no base list means discovery; a red post-switch check returns to the old env."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_release_package(
        tmp_path / 'ext', 'ext', '1.0.0')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    (data / 'releases' / f'{old_stamp}.json').unlink()
    (data / 'venvs' / old_stamp /
     claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).unlink()
    assert ds._ship_current_release(data) is None
    pyproject = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'first release over an old environment')
    _git(repo, 'push', '-q', 'origin', 'master')
    _FAKE_RELEASE_FLAGS['live_red'] = True
    failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert not failed['ok']
    assert _row(failed, 'live_check')['result'] == 'failed'
    assert ds._ship_current_stamp(data) == old_stamp
    new_stamp = failed['release']['stamp']
    payload = json.loads((data / 'releases' / f'{new_stamp}.json').read_text(encoding='utf-8'))
    assert payload['result'] == 'rolled_back'
    assert any(one.get('name') == 'ext' for one in payload['packages'])


def test_real_release_red_check_after_switch_rolls_back_and_restarts(tmp_path, monkeypatch):
    """A red live check returns current to the old env and restarts services on it."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_service_package(
        tmp_path / 'ext', 'ext', '1.0.0')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    log = tmp_path / 'tool.log'
    monkeypatch.setenv('FAKE_TOOL_LOG', str(log))
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    pyproject = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'red live service')
    _git(repo, 'push', '-q', 'origin', 'master')
    _FAKE_RELEASE_FLAGS['live_red'] = True
    failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert not failed['ok']
    assert _row(failed, 'live_check')['result'] == 'failed'
    assert ds._ship_current_stamp(data) == old_stamp
    new_stamp = failed['release']['stamp']
    assert new_stamp != old_stamp and (data / 'venvs' / new_stamp).is_dir()
    payload = json.loads((data / 'releases' / f'{new_stamp}.json').read_text(encoding='utf-8'))
    assert payload['result'] == 'rolled_back'
    text = log.read_text(encoding='utf-8') if log.exists() else ''
    assert text.count('systemctl --user restart ext.service') >= 2


def test_real_release_resume_after_interruption_finishes_live(tmp_path, monkeypatch):
    """An interruption after the real switch is finished by --resume without rebuilding."""
    repo, _remote = _make_release_repo(tmp_path)
    claude = tmp_path / 'claude'
    _use_real_release_env(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    pyproject = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', pyproject.read_text(encoding='utf-8'), 'second version')
    _git(repo, 'push', '-q', 'origin', 'master')
    original = drestart._ship_restart_begin
    calls = {'count': 0}

    def interrupt_once(*args, **kwargs):
        calls['count'] += 1
        if calls['count'] == 1:
            raise RuntimeError('interrupted after switch')
        return original(*args, **kwargs)

    monkeypatch.setattr(drestart, '_ship_restart_begin', interrupt_once)
    interrupted = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                                 claude_home=claude)
    assert not interrupted['ok']
    new_stamp = interrupted['release']['stamp']
    assert new_stamp != old_stamp
    assert ds._ship_current_stamp(data) == new_stamp
    resumed = ds.deploy_ship(repo, update=True, resume=True, worktree_root=tmp_path / 'base',
                             claude_home=claude)

    assert resumed['ok'], resumed['error']
    assert ds._ship_current_stamp(data) == new_stamp
    for step in ('release_list', 'build', 'check', 'switch'):
        assert _row(resumed, step)['reason'] == 'resume_after_switch'
    payload = json.loads((data / 'releases' / f'{new_stamp}.json').read_text(encoding='utf-8'))
    assert payload['result'] == 'live'


def test_real_release_incompatible_demands_stop_before_build(tmp_path, monkeypatch):
    """Two extensions demanding different exact third-party versions stop before any build."""
    repo, _remote = _make_release_repo(tmp_path)
    first_ext, _first_remote, first_head = _make_release_package(
        tmp_path / 'ext-a', 'ext-a', '1.0.0', pinned='shared==1.0\n')
    second_ext, _second_remote, second_head = _make_release_package(
        tmp_path / 'ext-b', 'ext-b', '1.0.0', pinned='shared==2.0\n')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext-a@ext-a', first_head, '1.0.0', first_ext)
    _add_registry_entry(claude, 'ext-b@ext-b', second_head, '1.0.0', second_ext)
    _use_real_release_env(monkeypatch)
    failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert not failed['ok']
    row = _row(failed, 'release_list')
    assert row['result'] == 'failed' and row['reason'] == 'locked_conflict'
    for bit in ('ext-a', 'ext-b', 'shared==1.0', 'shared==2.0'):
        assert bit in failed['error']
    assert not (Path(failed['data_dir']) / 'venvs' / 'current').exists()
    assert 'build' not in [one['step'] for one in failed['steps']]


def test_real_release_going_back_builds_the_earlier_list_again(tmp_path, monkeypatch):
    """Returning to an earlier list takes its checked generation, not a rebuild."""
    repo, _remote = _make_release_repo(tmp_path)
    claude = tmp_path / 'claude'
    _use_real_release_env(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    old_commit = _git(repo, 'rev-parse', 'master')
    pyproject = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', pyproject.read_text(encoding='utf-8'), 'second version')
    _git(repo, 'push', '-q', 'origin', 'master')
    second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)
    assert second['ok'], second['error']
    assert ds._ship_current_stamp(data) != old_stamp
    _git(repo, 'reset', '--hard', old_commit)
    again = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)

    assert again['ok'], again['error']
    assert again['release']['stamp'] == old_stamp
    assert ds._ship_current_stamp(data) == old_stamp
    row = _row(again, 'build')
    assert row['result'] == 'ok'
    assert row['detail'].startswith(f'took the finished environment {old_stamp}: ')
    assert not list((data / 'venvs').glob(old_stamp + '~*'))
    done = subprocess.run([str(data / 'venvs' / 'current' / 'bin' / 'python'), '-c',
                           'import importlib.metadata as m; print(m.version("clacoto"))'],
                          capture_output=True, text=True, timeout=60,
                          env={**os.environ, 'PYTHONPATH': ''})
    assert done.returncode == 0 and done.stdout.strip() == '0.1.0', done.stderr


def test_real_release_rolls_back_to_a_session_sibling_current(tmp_path, monkeypatch):
    """A failed release returns current to the exact session sibling folder it found."""
    repo, _remote = _make_release_repo(tmp_path)
    claude = tmp_path / 'claude'
    _use_real_release_env(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    venvs = data / 'venvs'
    sibling = old_stamp + '~session'
    old = venvs / old_stamp
    os.rename(old, venvs / sibling)
    (venvs / sibling / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).unlink()
    current = venvs / 'current'
    current.unlink()
    current.symlink_to(sibling)
    assert ds._ship_current_stamp(data) == sibling
    assert ds._ship_release_base(data).get('stamp') == old_stamp

    pyproject = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', pyproject.read_text(encoding='utf-8'), 'next version')
    _git(repo, 'push', '-q', 'origin', 'master')
    _FAKE_RELEASE_FLAGS['live_red'] = True
    failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert not failed['ok']
    assert failed['release']['stamp'] != old_stamp
    assert _row(failed, 'rollback')['result'] == 'ok'
    assert os.readlink(current) == sibling
    assert ds._ship_current_stamp(data) == sibling
    assert (venvs / sibling).is_dir()


def test_real_release_never_removes_planted_finished_old_environments(tmp_path, monkeypatch):
    """A whole trial release leaves every planted finished old environment on disk and reports them."""
    repo, _remote = _make_release_repo(tmp_path)
    claude = tmp_path / 'claude'
    _use_real_release_env(monkeypatch)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    venvs = data / 'venvs'
    old_time = time.time() - 10 * 24 * 3600
    planted = []
    for index in range(3):
        stamp = f'0.0.1@planted-{index}'
        target = venvs / stamp
        (target / 'bin').mkdir(parents=True)
        (target / 'bin' / 'python').write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
        (target / 'bin' / 'python').chmod(0o755)
        (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).write_text(
            stamp, encoding='utf-8')
        (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).write_text(
            json.dumps({'stamp': stamp, 'packages': [], 'locked': {}}), encoding='utf-8')
        os.utime(target, (old_time - index * 3600, old_time - index * 3600))
        planted.append(target)
    pyproject = repo / 'pyproject.toml'
    _bump_core_version(repo)
    _commit(repo, 'pyproject.toml', pyproject.read_text(encoding='utf-8'), 'bump core')
    _git(repo, 'push', '-q', 'origin', 'master')

    second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert second['ok'], second['error']
    assert all(one.is_dir() for one in planted)
    row = _row(second, 'cleanup')
    assert row['result'] == 'ok'
    assert '0.0.1@planted-2' in row['detail']
    assert 'cct deploy_.deploy_env --apply' in row['detail']
    log = Path(second['log']).read_text(encoding='utf-8')
    assert '0.0.1@planted-2' in log and 'cct deploy_.deploy_env --apply' in log


def test_real_release_first_release_over_old_unit_same_port_is_green(tmp_path, monkeypatch):
    """Proof: old env unit under another name on the same port is stopped, replaced, and green."""
    repo, _remote = _make_release_repo(tmp_path)
    server, port = _start_health_server('1.0.0')
    try:
        extension, _extension_remote, extension_head = _make_service_package(
            tmp_path / 'ext', 'ext', '1.0.0', port=port,
            replaces=('legacy-agent.service',), after_release='example-session install')
        claude = tmp_path / 'claude'
        _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
        _use_real_release_env(monkeypatch)
        bin_dir = _fake_bins(tmp_path, monkeypatch)
        _hide_uv(monkeypatch, bin_dir)
        units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
        units.mkdir(parents=True, exist_ok=True)
        old_text = '[Unit]\nDescription=old agent\n[Service]\nExecStart=/bin/true\n'
        (units / 'legacy-agent.service').write_text(old_text, encoding='utf-8')
        log = tmp_path / 'tool.log'
        monkeypatch.setenv('FAKE_TOOL_LOG', str(log))
        res = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                             claude_home=claude)

        assert res['ok'], res['error']
        assert res['next'] == 'example-session install'
        assert (units / 'ext.service').is_file()
        assert not (units / 'legacy-agent.service').exists()
        text = log.read_text(encoding='utf-8') if log.exists() else ''
        stop_at = text.find('systemctl --user stop legacy-agent.service')
        enable_at = text.find('systemctl --user enable --now ext.service')
        assert 0 <= stop_at < enable_at
        assert 'enable --now legacy-agent.service' not in text
        assert 'example-session' not in text
    finally:
        server.shutdown()
        server.server_close()


def test_real_release_rollback_restores_the_old_unit_byte_for_byte(tmp_path, monkeypatch):
    """Proof: a red release over the old env puts the replaced unit back exactly enabled+active."""
    repo, _remote = _make_release_repo(tmp_path)
    claude = tmp_path / 'claude'
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    (data / 'releases' / f'{old_stamp}.json').unlink()
    (data / 'venvs' / old_stamp /
     claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).unlink()
    server, port = _start_health_server('1.0.0')
    try:
        extension, _extension_remote, extension_head = _make_service_package(
            tmp_path / 'ext', 'ext', '1.0.0', port=port,
            replaces=('legacy-agent.service',))
        _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
        units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
        units.mkdir(parents=True, exist_ok=True)
        old_text = '[Unit]\nDescription=old agent\n[Service]\nExecStart=/bin/true\n'
        old_file = units / 'legacy-agent.service'
        old_file.write_text(old_text, encoding='utf-8')
        _FAKE_RELEASE_FLAGS['live_red'] = True
        failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                                claude_home=claude)

        assert not failed['ok']
        assert ds._ship_current_stamp(data) == old_stamp
        assert old_file.read_text(encoding='utf-8') == old_text
        assert not (units / 'ext.service').exists()
        state = json.loads((tmp_path / 'fake-systemd-state.json').read_text(encoding='utf-8'))
        old_state = state['units']['legacy-agent.service']
        assert old_state['UnitFileState'] == 'enabled'
        assert old_state['ActiveState'] == 'active'
        edited = old_text.replace('old agent', 'old agent, edited by a person')   # between the attempts
        old_file.write_text(edited, encoding='utf-8')
        again = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base', claude_home=claude)
        assert not again['ok']
        assert old_file.read_text(encoding='utf-8') == edited
    finally:
        _FAKE_RELEASE_FLAGS['live_red'] = False
        server.shutdown()
        server.server_close()


def test_real_release_removed_record_stops_disables_and_removes_the_unit(tmp_path, monkeypatch):
    """Proof: a record that disappeared from the package is stopped, disabled, removed and reported."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_service_package(
        tmp_path / 'ext', 'ext', '1.0.0')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    assert (units / 'ext.service').is_file()
    service = extension / 'ext' / 'service_' / 'service.py'
    service.write_text('SERVICES = []\n', encoding='utf-8')
    pyproject = extension / 'pyproject.toml'
    pyproject.write_text(pyproject.read_text(encoding='utf-8').replace(
        'version = "1.0.0"', 'version = "1.0.1"'), encoding='utf-8')
    _git(extension, 'add', '-A')
    _git(extension, 'commit', '-qm', 'remove the service record')
    _git(extension, 'push', '-q', 'origin', 'master')
    new_head = _git(extension, 'rev-parse', 'HEAD')
    _add_registry_entry(claude, 'ext@ext', new_head, '1.0.1', extension)
    second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert second['ok'], second['error']
    assert not (units / 'ext.service').exists()
    assert 'removed: ext.service' in _row(second, 'restart')['detail']


def test_real_release_changed_timer_restarts_only_the_timer(tmp_path, monkeypatch):
    """Proof: a changed timer is re-read with restart timer; the job itself is never started."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_service_package(
        tmp_path / 'ext', 'ext', '1.0.0', may_restart=True, schedule='*:0/5')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    log = tmp_path / 'tool.log'
    monkeypatch.setenv('FAKE_TOOL_LOG', str(log))
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    assert (units / 'ext.timer').is_file()
    first_text = log.read_text(encoding='utf-8')
    assert 'restart ext.timer' in first_text
    assert 'enable --now ext.service' not in first_text
    log.write_text('', encoding='utf-8')
    service = extension / 'ext' / 'service_' / 'service.py'
    service.write_text(service.read_text(encoding='utf-8').replace(
        "schedule='*:0/5'", "schedule='*:0/10'"), encoding='utf-8')
    pyproject = extension / 'pyproject.toml'
    pyproject.write_text(pyproject.read_text(encoding='utf-8').replace(
        'version = "1.0.0"', 'version = "1.0.1"'), encoding='utf-8')
    _git(extension, 'add', '-A')
    _git(extension, 'commit', '-qm', 'change the timer')
    _git(extension, 'push', '-q', 'origin', 'master')
    new_head = _git(extension, 'rev-parse', 'HEAD')
    _add_registry_entry(claude, 'ext@ext', new_head, '1.0.1', extension)
    second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert second['ok'], second['error']
    text = log.read_text(encoding='utf-8')
    assert 'restart ext.timer' in text
    assert 'restart ext.service' not in text
    assert 'enable --now ext.service' not in text
    assert 'timer(s) managed' in _row(second, 'restart')['detail']


def test_real_release_detects_a_restart_that_kept_the_same_process(tmp_path, monkeypatch):
    """Proof: a restart that leaves MainPID and its start timestamp unchanged is an error."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_service_package(
        tmp_path / 'ext', 'ext', '1.0.0')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    monkeypatch.setenv('FAKE_SYSTEMD_SAME_PROCESS', '1')
    failed = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                            claude_home=claude)

    assert not failed['ok']
    row = _row(failed, 'restart')
    assert row['result'] == 'failed'
    assert 'same process' in row['detail']


def test_real_release_resume_after_crash_between_stop_and_start_finishes(tmp_path, monkeypatch):
    """Proof: after the old unit is stopped and removed, --resume installs and starts the new one."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_service_package(
        tmp_path / 'ext', 'ext', '1.0.0')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    _use_real_release_env(monkeypatch)
    bin_dir = _fake_bins(tmp_path, monkeypatch)
    _hide_uv(monkeypatch, bin_dir)
    first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                           claude_home=claude)
    assert first['ok'], first['error']
    data = Path(first['data_dir'])
    old_stamp = first['release']['stamp']
    units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    service = extension / 'ext' / 'service_' / 'service.py'
    text = service.read_text(encoding='utf-8').replace(
        'name="ext"', 'name="ext-new"')
    service.write_text(text, encoding='utf-8')
    pyproject = extension / 'pyproject.toml'
    pyproject.write_text(pyproject.read_text(encoding='utf-8').replace(
        'version = "1.0.0"', 'version = "1.0.1"'), encoding='utf-8')
    _git(extension, 'add', '-A')
    _git(extension, 'commit', '-qm', 'rename the service')
    _git(extension, 'push', '-q', 'origin', 'master')
    new_head = _git(extension, 'rev-parse', 'HEAD')
    _add_registry_entry(claude, 'ext@ext', new_head, '1.0.1', extension)
    real_install = dapply.systemd_service_record_install
    called = {'count': 0}

    def crash_once(record, runtime, **kwargs):
        called['count'] += 1
        if called['count'] == 1:
            raise SystemExit('simulated crash between stop and start')
        return real_install(record, runtime, **kwargs)

    monkeypatch.setattr(dapply, 'systemd_service_record_install', crash_once)
    with pytest.raises(SystemExit):
        ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                       claude_home=claude)
    crashed_path = max((data / 'releases').glob('*.json'),
                       key=lambda one: one.stat().st_mtime)
    crashed = json.loads(crashed_path.read_text(encoding='utf-8'))
    stored_snapshot = crashed['services']['snapshot']
    new_stamp = max((data / 'releases').glob('*.json'),
                    key=lambda one: one.stat().st_mtime).stem
    assert new_stamp != old_stamp
    assert ds._ship_current_stamp(data) == new_stamp
    assert not (units / 'ext.service').exists()
    assert not (units / 'ext-new.service').exists()
    payload = json.loads((data / 'releases' / f'{new_stamp}.json').read_text(encoding='utf-8'))
    assert payload['result'] == 'checked'
    resumed = ds.deploy_ship(repo, update=True, resume=True,
                             worktree_root=tmp_path / 'base', claude_home=claude)

    assert resumed['ok'], resumed['error']
    assert ds._ship_current_stamp(data) == new_stamp
    assert not (units / 'ext.service').exists()
    assert (units / 'ext-new.service').is_file()
    payload = json.loads((data / 'releases' / f'{new_stamp}.json').read_text(encoding='utf-8'))
    assert payload['result'] == 'live'
    assert payload['services']['snapshot'] == stored_snapshot


def test_dry_run_names_service_units_read_from_package_sources(tmp_path):
    """Dry-run reads service_/service.py from release checkouts and names write/replace/restart."""
    repo, _remote = _make_release_repo(tmp_path)
    extension, _extension_remote, extension_head = _make_service_package(
        tmp_path / 'ext', 'ext', '1.0.0', may_restart=True,
        replaces=('legacy-agent.service',), after_release='example-session install')
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
    data = tmp_path / 'data'
    data.mkdir()
    res = ds.deploy_ship(repo, update=True, dry_run=True,
                         worktree_root=tmp_path / 'base', claude_home=claude,
                         data_dir=str(data))

    assert res['ok'], res['error']
    assert res['dry_run'] is True
    text = '\n'.join(res['commands'])
    assert 'write ext.service' in text
    assert 'replace legacy-agent.service' in text
    assert 'restart ext.service' in text
    assert res['next'] == 'example-session install'
    assert not (data / 'releases').exists()
    assert not (data / 'venvs').exists()


def test_real_release_may_not_restart_names_the_old_version_and_stays_green(tmp_path, monkeypatch):
    """A no-restart service still answering the previous version is reported still old, not red."""
    repo, _remote = _make_release_repo(tmp_path)
    server, port = _start_health_server('1.0.0')
    try:
        extension, _extension_remote, extension_head = _make_service_package(
            tmp_path / 'ext', 'ext', '1.0.0', port=port, may_restart=False)
        claude = tmp_path / 'claude'
        _add_registry_entry(claude, 'ext@ext', extension_head, '1.0.0', extension)
        _use_real_release_env(monkeypatch)
        bin_dir = _fake_bins(tmp_path, monkeypatch)
        _hide_uv(monkeypatch, bin_dir)
        first = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                               claude_home=claude)
        assert first['ok'], first['error']
        pyproject = extension / 'pyproject.toml'
        pyproject.write_text(pyproject.read_text(encoding='utf-8').replace(
            'version = "1.0.0"', 'version = "1.0.1"'), encoding='utf-8')
        service = extension / 'ext' / 'service_' / 'service.py'
        service.write_text(service.read_text(encoding='utf-8').replace(
            'VERSION = "1.0.0"', 'VERSION = "1.0.1"'), encoding='utf-8')
        _git(extension, 'add', '-A')
        _git(extension, 'commit', '-qm', 'bump the no-restart service')
        _git(extension, 'push', '-q', 'origin', 'master')
        new_head = _git(extension, 'rev-parse', 'HEAD')
        _add_registry_entry(claude, 'ext@ext', new_head, '1.0.1', extension)
        second = ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                                claude_home=claude)

        assert second['ok'], second['error']
        assert 'still old: ext.service' in _row(second, 'live_check')['detail']
    finally:
        server.shutdown()
        server.server_close()


def test_a_slow_publish_that_finished_is_published(tmp_path, monkeypatch):
    """The installed copy answers, not the minutes: a late command that did its work is no fault."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    claude = tmp_path / 'claude'
    _registry(claude, 'demo@demo', _git(repo, 'rev-parse', 'master'), '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tmp_path / 'tool.log'))
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    clock, limits, real_run = {'now': 0.0}, [], dpublish.deploy_command_run

    def slow_run(argv, *args, **kwargs):
        if argv[:2] == ['claude', 'plugin']:
            clock['now'] += 10_000
            limits.append(kwargs['timeout'])
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(switch_time, 'time', SimpleNamespace(monotonic=lambda: clock['now'], sleep=lambda seconds: None))
    monkeypatch.setattr(dpublish, 'deploy_command_run', slow_run)
    done = ds.deploy_ship(repo, ['feature'], push=True,
                          worktree_root=tmp_path / 'base', claude_home=claude)
    assert done['ok'], done['error']
    assert _row(done, 'publish')['result'] == 'ok'
    assert limits == [300.0, 300.0]


def test_publish_goes_last_and_a_failed_publish_resumes_only_the_publish(tmp_path, monkeypatch):
    """switch, restart, live_check, publish: a red publish keeps the new env, `--resume` only publishes."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    claude = tmp_path / 'claude'
    _registry(claude, 'demo@demo', _git(repo, 'rev-parse', 'master'), '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tmp_path / 'tool.log'))
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    monkeypatch.setenv('FAKE_CLAUDE_FAIL', '1')
    failed = ds.deploy_ship(repo, ['feature'], push=True,
                            worktree_root=tmp_path / 'base', claude_home=claude)
    assert not failed['ok']
    names = [one['step'] for one in failed['steps']]
    assert names.index('switch') < names.index('restart') < names.index('live_check') < names.index('publish')
    assert _row(failed, 'restart')['result'] == 'skipped'
    assert _row(failed, 'live_check')['result'] == 'ok'
    publish = _row(failed, 'publish')
    assert publish['result'] == 'failed' and 'demo@demo' in publish['detail']
    assert '--resume' in failed['next']
    data = Path(failed['data_dir'])
    payload = json.loads((data / 'releases' / f'{failed["release"]["stamp"]}.json').read_text(encoding='utf-8'))
    assert payload['result'] == 'checked'
    assert ds._ship_current_stamp(data) == failed['release']['stamp']
    monkeypatch.delenv('FAKE_CLAUDE_FAIL', raising=False)
    again = ds.deploy_ship(repo, None, push=True, resume=True,
                           worktree_root=tmp_path / 'base', claude_home=claude)
    assert again['ok'], again['error']
    assert _row(again, 'restart')['result'] == 'skipped'
    assert _row(again, 'restart')['reason'] == 'already_done'
    assert _row(again, 'live_check')['result'] == 'skipped'
    assert _row(again, 'publish')['result'] == 'ok'
    payload = json.loads((data / 'releases' / f'{again["release"]["stamp"]}.json').read_text(encoding='utf-8'))
    assert payload['result'] == 'live'


def test_check_proves_installed_launchers_answer_from_the_new_environment(tmp_path, monkeypatch):
    """A launcher that only answers from the old environment stops the release before the switch."""
    repo, _remote = _make_repo(tmp_path, plugin=True)
    _feature(repo)
    claude = tmp_path / 'claude'
    _registry(claude, 'clacoto@clacoto', _git(repo, 'rev-parse', 'master'), '0.9.0')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_CLAUDE_REPO', str(repo))
    copy = tmp_path / 'copy'
    (copy / '.claude-plugin').mkdir(parents=True)
    (copy / '.claude-plugin' / 'plugin.json').write_text(
        json.dumps({'name': 'clacoto', 'version': '0.9.0'}) + '\n', encoding='utf-8')
    (copy / 'scripts' / 'claude_plugin').mkdir(parents=True)
    (copy / 'scripts' / 'claude_plugin' / '__init__.py').write_text('', encoding='utf-8')
    (copy / 'scripts' / 'claude_plugin' / 'claude_plugin_launcher.py').write_text(
        'def claude_plugin_launcher_python_ready(py, timeout=5):\n    return False\n', encoding='utf-8')
    _add_registry_entry(claude, 'clacoto@clacoto', _git(repo, 'rev-parse', 'master'), '0.9.0', copy)
    res = ds.deploy_ship(repo, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)
    assert not res['ok']
    row = _row(res, 'check')
    assert row['result'] == 'failed'
    assert str(copy) in row['detail'] and 'new environment' in row['detail']
    assert 'still on the previous environment' in row['detail']
    assert not any(one['step'] == 'switch' for one in res['steps'])


# ——— release attacks: a switch that is done but too slow, a killed run, a hand-edited unit ———

def test_slow_switch_rolls_back_to_the_previous_release(tmp_path, monkeypatch):
    """A switch that moved `current` but took too long is an after-switch failure: rollback."""
    repo, go, _units = _attack_world(tmp_path, monkeypatch, [_service_record('demo')])
    first = go()
    assert first['ok'], first['error']
    previous = first['release']['stamp']
    _attack_bump(repo, '0.2.0')
    _attack_slow_switch(monkeypatch)
    second = go()
    assert not second['ok']
    row = _row(second, 'switch')
    assert row['result'] == 'failed' and row['reason'] == 'switch_timeout'
    assert 'switch timed out after' in row['detail']
    assert ds._ship_current_stamp(Path(first['data_dir'])) == previous, second['error']


def test_second_run_after_a_slow_switch_keeps_the_way_back(tmp_path, monkeypatch):
    """`previous` is written before the link moves, so the next run rolls back to it too."""
    repo, go, _units = _attack_world(tmp_path, monkeypatch, [_service_record('demo')])
    first = go()
    assert first['ok'], first['error']
    previous = first['release']['stamp']
    _attack_bump(repo, '0.2.0')
    with monkeypatch.context() as ctx:
        _attack_slow_switch(ctx)
        go()
    _FAKE_RELEASE_FLAGS['live_red'] = True
    second = go()
    assert ds._ship_current_stamp(Path(first['data_dir'])) == previous, str(second['error'])[:200]


def test_killed_run_takes_a_fresh_snapshot(tmp_path, monkeypatch):
    """A run killed after the check, a unit edited by hand, then a red run: rollback keeps the edit."""
    repo, go, units = _attack_world(tmp_path, monkeypatch, [_service_record('demo')])
    first = go()
    assert first['ok'], first['error']
    _attack_bump(repo, '0.2.0')
    real = dswitch._ship_switch_step

    class Dead(BaseException):
        pass

    def die(*args, **kwargs):
        raise Dead()

    monkeypatch.setattr(dswitch, '_ship_switch_step', die)
    with pytest.raises(Dead):
        go()
    monkeypatch.setattr(dswitch, '_ship_switch_step', real)
    unit = units / 'demo.service'
    edited = unit.read_text() + '# owner edit made after the killed release\n'
    unit.write_text(edited)
    _FAKE_RELEASE_FLAGS['live_red'] = True
    second = go()
    assert _row(second, 'rollback')['result'] == 'ok', second['error']
    assert unit.read_text() == edited, 'rollback wrote a snapshot of another day'


def test_silent_launcher_is_a_stop(tmp_path):
    """A launcher that prints nothing with exit 0 is not a pass: no answer is a stop."""
    copy = tmp_path / 'copy'
    scripts = copy / 'scripts' / 'claude_plugin'
    scripts.mkdir(parents=True)
    (scripts / '__init__.py').write_text('')
    (scripts / 'claude_plugin_launcher.py').write_text('import sys\nsys.exit(0)\n')
    _add_registry_entry(tmp_path / 'claude', 'x@x', 'a' * 40, '1', copy)
    assert dlive._ship_installed_launcher_check(sys.executable, tmp_path / 'claude', {})


@pytest.mark.parametrize('kind', ['mask', 'link'])
def test_unit_link_and_mask_are_restored_by_rollback(tmp_path, monkeypatch, kind):
    """A unit that is a link keeps its kind on rollback; a mask stops before the switch."""
    repo, go, units = _attack_world(tmp_path, monkeypatch, [_service_record('demo')])
    units.mkdir(parents=True)
    target = Path('/dev/null') if kind == 'mask' else tmp_path / 'dotfiles.service'
    if kind == 'link':
        target.write_text('[Service]\nExecStart=/bin/true\n')
    (units / 'other.service').write_text('')
    (units / 'demo.service').symlink_to(target)
    first = go()
    _attack_bump(repo, '0.2.0')
    if first['ok']:
        if (units / 'demo.service').exists() or (units / 'demo.service').is_symlink():
            (units / 'demo.service').unlink()
        if kind == 'link':
            target.write_text('[Service]\nExecStart=/bin/true\n')
        (units / 'demo.service').symlink_to(target)
    _FAKE_RELEASE_FLAGS['live_red'] = True
    second = go()
    unit = units / 'demo.service'
    assert unit.is_symlink() and os.readlink(unit) == str(target), (
        f'after rollback the link is gone; first={first["ok"]} second={second["error"][:90]}')
    if kind == 'link':
        assert target.read_text() == '[Service]\nExecStart=/bin/true\n'


def test_foreign_process_on_the_port_does_not_pass_the_live_check(tmp_path, monkeypatch):
    """Besides the health answer: the unit is active and the socket belongs to its process."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({'service': 'demo', 'version': '1.0'}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(
            dsnap, '_ship_unit_show',
            lambda *args, **kwargs: ({'ActiveState': 'failed', 'MainPID': '0',
                                      'UnitFileState': 'enabled'}, ''))
        record = _service_record('demo', port=server.server_port, health='/health')
        error, _still = dlive._ship_service_live(
            [record], {'packages': [{'name': 'demo', 'version': '1.0', 'commit': 'a' * 40}]},
            tmp_path, {}, None, None)
    finally:
        server.shutdown()
    assert error, 'our service is dead, a foreign process answers, the check is green'


def test_dropin_overriding_exec_start_stops_before_the_switch(tmp_path, monkeypatch):
    """A `<unit>.d/*.conf` that sets ExecStart stops the release before `current` moves."""
    repo, go, units = _attack_world(tmp_path, monkeypatch, [_service_record('demo')])
    (units / 'demo.service.d').mkdir(parents=True)
    (units / 'demo.service.d' / 'override.conf').write_text(
        '[Service]\nExecStart=\nExecStart=/old/env/bin/demo\n')
    result = go()
    assert not result['ok'] or 'override.conf' in json.dumps(result) \
        or '.service.d' in json.dumps(result)


# ——— second attack round ———

def test_snapshot_keeps_a_dangling_link_and_restores_it(tmp_path, monkeypatch):
    """A unit that is a link to a missing file keeps its kind and target on rollback."""
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(dsnap, '_ship_unit_show',
                        lambda *args, **kwargs: ({'UnitFileState': 'enabled',
                                                  'ActiveState': 'active'}, ''))
    units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    units.mkdir(parents=True)
    (units / 'demo.service').symlink_to(tmp_path / 'gone.service')
    from clacoto.deploy_.deploy_command import DeployCommandLog
    log = DeployCommandLog(None)
    snapshot, error = dsnap._ship_service_snapshot(['demo.service'], tmp_path, log, 10.0)
    assert not error, error
    assert snapshot['demo.service']['kind'] == 'link'
    assert snapshot['demo.service']['target'] == str(tmp_path / 'gone.service')
    (units / 'demo.service').unlink()
    (units / 'demo.service').write_text('[Service]\nExecStart=/new\n')
    res = {'commands': []}
    payload = {'services': {'snapshot': snapshot}}
    restore_error = dsnap._ship_service_restore_snapshot(
        res, log, tmp_path, tmp_path / 'data', payload, {})
    assert not restore_error, restore_error
    assert (units / 'demo.service').is_symlink()
    assert os.readlink(units / 'demo.service') == str(tmp_path / 'gone.service')


def test_masked_unit_of_a_previous_record_is_not_a_stop(tmp_path, monkeypatch):
    """The mask stop is for our own records; a previous record's mask is restored as-is."""
    monkeypatch.setattr(dsnap, '_ship_unit_show',
                        lambda *args, **kwargs: ({'UnitFileState': 'disabled',
                                                  'ActiveState': 'inactive'}, ''))
    units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    units.mkdir(parents=True)
    (units / 'old.service').symlink_to('/dev/null')
    from clacoto.deploy_.deploy_command import DeployCommandLog
    log = DeployCommandLog(None)
    snapshot, error = dsnap._ship_service_snapshot(
        ['old.service'], tmp_path, log, 10.0, masked_units={'demo.service'})
    assert not error, error
    assert snapshot['old.service']['kind'] == 'link'
    assert snapshot['old.service']['target'] == '/dev/null'
    _snapshot, error = dsnap._ship_service_snapshot(
        ['old.service'], tmp_path, log, 10.0, masked_units={'old.service'})
    assert 'masked' in error, 'our own masked unit must stop'


def test_dropin_check_only_looks_at_our_units(tmp_path, monkeypatch):
    """A drop-in for a foreign unit is not our release's business."""
    units = tmp_path / 'home' / '.config' / 'systemd' / 'user'
    (units / 'other.service.d').mkdir(parents=True)
    (units / 'other.service.d' / 'override.conf').write_text(
        '[Service]\nExecStart=/other/bin/other\n')
    assert dsvc._ship_dropin_check([_service_record('demo')]) == ''
    (units / 'demo.service.d').mkdir(parents=True)
    (units / 'demo.service.d' / 'override.conf').write_text(
        '[Service]\nExecStart=/old/bin/demo\n')
    error = dsvc._ship_dropin_check([_service_record('demo')])
    assert 'override.conf' in error


@pytest.mark.parametrize('argv, same', [
    ('/x/bin/demo --port 1 --name a b', True), ('/x/bin/demo --port 2 --name a b', False)])
def test_exec_start_matches_what_systemd_prints(tmp_path, argv, same):
    """The command systemd reports, in its own shape, is compared with the unit file."""
    unit = tmp_path / 'demo.service'
    unit.write_text('[Service]\nExecStart=/x/bin/demo --port 1 --name "a b"\n')
    shown = (f'{{ path=/x/bin/demo ; argv[]={argv} ; ignore_errors=no ; start_time=[n/a] ; '
             'stop_time=[n/a] ; pid=0 ; code=(null) ; status=0/0 }')
    assert (dapply._ship_exec_start_matches(unit, shown) == '') is same


def test_live_check_socket_belongs_to_the_unit_process(tmp_path, monkeypatch):
    """A health answer from the unit's own process passes; a foreign holder stops."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({'service': 'demo', 'version': '1.0'}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
    try:
        # The runtime path goes through a link, the process names the real folder.
        link = tmp_path / 'current'
        link.symlink_to(Path(sys.executable).parent.parent)
        monkeypatch.setattr(dl, '_ship_current_python',
                            lambda data: str(link / 'bin' / 'python'))
        record = _service_record('demo', port=server.server_port, health='/health')
        payload = {'packages': [{'name': 'demo', 'version': '1.0', 'commit': 'a' * 40}]}
        monkeypatch.setattr(dsnap, '_ship_unit_show',
                            lambda *args, **kwargs: ({'ActiveState': 'active',
                                                      'MainPID': str(os.getpid())}, ''))
        error, _still = dlive._ship_service_live([record], payload, tmp_path, {}, None, None)
        assert error == '', error
        monkeypatch.setattr(dsnap, '_ship_unit_show',
                            lambda *args, **kwargs: ({'ActiveState': 'active',
                                                      'MainPID': str(child.pid)}, ''))
        error, _still = dlive._ship_service_live([record], payload, tmp_path, {}, None, None)
        assert 'socket' in error, error
    finally:
        child.kill()
        child.wait(timeout=5)
        server.shutdown()


def test_launcher_exit_without_output_is_a_stop(tmp_path):
    """rc 3 and no JSON is a stop naming the copy, like rc 0 and no JSON."""
    copy = tmp_path / 'copy'
    scripts = copy / 'scripts' / 'claude_plugin'
    scripts.mkdir(parents=True)
    (scripts / '__init__.py').write_text('')
    (scripts / 'claude_plugin_launcher.py').write_text('import sys\nsys.exit(3)\n')
    _add_registry_entry(tmp_path / 'claude', 'x@x', 'a' * 40, '1', copy)
    error = dlive._ship_installed_launcher_check(sys.executable, tmp_path / 'claude', {})
    assert error and 'no answer' in error


def test_ship_release_event_names_the_previous_version_of_each_package(monkeypatch, tmp_path):
    """A switch writes one `deploy.release` row per package, from the previous release."""
    from clacoto.event_ import event_core
    seen = []
    monkeypatch.setattr(event_core, 'event_core_note',
                        lambda kind, payload, **kw: seen.append((kind, payload)))
    dl._ship_release_event(tmp_path / 'clacoto', 'switch',
                           {'packages': [{'name': 'core', 'version': '1.1'},
                                         {'name': 'tools', 'version': '2.1'}]},
                           {'packages': [{'name': 'core', 'version': '1.0'}]}, 'live')
    assert seen == [
        ('deploy.release', {'repo': 'clacoto', 'action': 'switch', 'package': 'core',
                            'version_from': '1.0', 'version_to': '1.1', 'result': 'live'}),
        ('deploy.release', {'repo': 'clacoto', 'action': 'switch', 'package': 'tools',
                            'version_from': '', 'version_to': '2.1', 'result': 'live'})]



def test_noop_switch_keeps_the_journal_row_without_a_page_event(monkeypatch, tmp_path):
    """An unchanged switch stays in the journal for stats and sends no page event."""
    from clacoto.clacoto import clacoto_journal
    from clacoto.event_ import event_core
    page, journal_rows = [], []
    monkeypatch.setattr(event_core, 'event_core_note',
                        lambda kind, payload, **kw: page.append((kind, payload)))
    monkeypatch.setattr(clacoto_journal, 'clacoto_journal_append',
                        lambda kind, payload, **kw: journal_rows.append((kind, payload)) or True)
    dl._ship_release_event(
        tmp_path / 'addon', 'switch', {'packages': [{'name': 'addon', 'version': '1.0'}]},
        {'packages': [{'name': 'addon', 'version': '1.0'}]}, 'live')
    assert page == []
    assert journal_rows == [
        ('deploy.release', {'repo': 'addon', 'action': 'switch', 'package': 'addon',
                            'version_from': '1.0', 'version_to': '1.0', 'result': 'live'})]

def test_ship_release_event_carries_the_seconds_of_the_installation(monkeypatch, tmp_path):
    """The steps of the run are one sum; the landing inside them is recorded elsewhere."""
    from clacoto.event_ import event_core
    seen = []
    monkeypatch.setattr(event_core, 'event_core_note',
                        lambda kind, payload, **kw: seen.append(payload))
    dl._ship_release_event(tmp_path / 'clacoto', 'switch', {'packages': [{'name': 'core', 'version': '1.1'}]},
                           None, 'live', [{'step': 'integrate', 'sec': 300.0}, {'step': 'build', 'sec': 20.5},
                                          {'step': 'switch', 'sec': 4.0}])
    assert [one['seconds'] for one in seen] == [24.5]


def test_ship_release_event_without_packages_writes_nothing(monkeypatch, tmp_path):
    """A release payload without packages writes no row."""
    from clacoto.event_ import event_core
    seen = []
    monkeypatch.setattr(event_core, 'event_core_note',
                        lambda kind, payload, **kw: seen.append((kind, payload)))
    dl._ship_release_event(tmp_path / 'clacoto', 'rollback', {'packages': []}, None, 'rolled_back')
    assert seen == []


def _start_health_server(version, port=0):
    """A real local health endpoint on a high port, answering with one package version."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({'service': 'ext', 'version': version}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def _attack_world(tmp_path, monkeypatch, records):
    """A fake release world: one repo, fake bins, service discovery pinned to `records`."""
    repo, _remote = _make_repo(tmp_path)
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_TOOL_LOG', str(tmp_path / 'log'))
    _patch_service_discover(monkeypatch, records)

    def go(**kwargs):
        return ds.deploy_ship(repo, update=True, worktree_root=tmp_path / 'base',
                              claude_home=tmp_path / 'claude', **kwargs)
    return repo, go, tmp_path / 'home' / '.config' / 'systemd' / 'user'


def _attack_bump(repo, version):
    """Bump the repo's declared version and push it, as a landed change would."""
    import re
    pyproject = repo / 'pyproject.toml'
    pyproject.write_text(re.sub(r'version = "[^"]+"', f'version = "{version}"',
                                pyproject.read_text()))
    (repo / f'bump-{version}.txt').write_text(version)
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', version)
    _git(repo, 'push', '-q', 'origin', 'master')


def _attack_slow_switch(monkeypatch):
    """Make the switch's fake clock jump past its limit after the link has moved."""
    clock = {'now': 0.0}

    def sleep(seconds):
        clock['now'] += seconds

    monkeypatch.setattr(switch_time, 'time', SimpleNamespace(
        monotonic=lambda: clock['now'], sleep=sleep))
    real = dl.claude_plugin_venv_release_switch

    def slow(data, stamp):
        got = real(data, stamp)
        clock['now'] += dl.DEPLOY_SHIP_TIMEOUTS['switch'] + 1
        return got

    monkeypatch.setattr(dl, 'claude_plugin_venv_release_switch', slow)
