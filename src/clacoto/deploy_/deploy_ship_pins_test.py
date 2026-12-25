"""Tests for `deploy_ship_pins`: consumer pin discovery, rewriting and idempotent resume."""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
import pytest
import clacoto.deploy_.deploy_ship as ds
import clacoto.deploy_.deploy_ship_switch as dw
import clacoto.deploy_.deploy_ship_release as dl
import clacoto.deploy_.deploy_ship_pins as dp
from claude_plugin import claude_plugin_venv
from clacoto_tools.systemd_.systemd_service_record import ServiceRecord
from clacoto.deploy_.deploy_ship_test_helpers import *  # noqa: F401,F403

def test_no_push_next_command_keeps_pins_when_asked(tmp_path, monkeypatch):
    """The printed resume command carries the requested --pins step, not a bare resume."""
    repo, remote = _make_repo(tmp_path)
    _feature(repo)
    _fake_bins(tmp_path, monkeypatch)
    res = ds.deploy_ship(repo, ['feature'], push=False, pins=True,
                         worktree_root=tmp_path / 'pins-base-scratch',
                         claude_home=tmp_path / 'claude')

    assert res['ok']
    assert _row(res, 'push')['reason'] == 'push_required'
    assert '--resume' in res['next'] and '--push' in res['next'] and '--pins' in res['next']
    assert _git(remote, 'rev-parse', 'master') != _git(repo, 'rev-parse', 'master')

def test_pins_bump_two_packages_with_subdirectory_and_resume_is_idempotent(tmp_path, monkeypatch):
    """Consumer pins for two packages from one repo, including #subdirectory, get one worktree branch."""
    base, _remote = _make_repo(tmp_path, name='base')
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    head = _git(base, 'rev-parse', 'master')
    consumer, consumer_remote = _make_consumer(
        tmp_path, name='consumer', old=old,
        regen_goldens='echo golden > regenerated.txt')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setenv('FAKE_UV_REPO', str(consumer))
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])

    res = ds.deploy_ship(base, ['feature'], push=True, pins=True,
                         worktree_root=tmp_path / 'pins-base-scratch', claude_home=tmp_path / 'claude')

    assert res['ok'], res['error']
    pins = _row(res, 'pins')
    assert pins['result'] == 'ok'
    head = res['head']
    branch = f'ship-pins-{head[:12]}'
    again_old = _git(consumer, 'rev-parse', 'master')
    assert _git(consumer, 'rev-parse', f'refs/heads/{branch}')
    assert _git(consumer, 'rev-parse', 'master') == again_old
    assert _git(consumer_remote, 'rev-parse', 'master') == again_old
    main_pins = _git(consumer, 'show', 'master:requirements-pinned.txt')
    assert old in main_pins and head not in main_pins
    branch_pins = _git(consumer, 'show', f'{branch}:requirements-pinned.txt')
    branch_pyproject = _git(consumer, 'show', f'{branch}:pyproject.toml')
    assert head in branch_pins and head in branch_pyproject
    assert old not in branch_pins and old not in branch_pyproject
    assert branch_pins.count(head) == 2
    assert '#subdirectory=clacoto-tools' in branch_pins
    assert 'subdirectory = "clacoto-tools"' in branch_pyproject
    assert 'regenerated.txt' in _git(consumer, 'ls-tree', '-r', '--name-only', branch)
    assert _row(res, 'pins')['detail'].count(branch) == 1
    first_commit = _git(consumer, 'rev-parse', branch)

    resumed = ds.deploy_ship(base, None, push=True, resume=True, pins=True,
                             worktree_root=tmp_path / 'pins-base-scratch',
                             claude_home=tmp_path / 'claude')

    assert resumed['ok'], resumed['error']
    assert _git(consumer, 'rev-parse', branch) == first_commit

def test_pins_failure_leaves_the_worktree_and_resume_finishes_it(tmp_path, monkeypatch):
    """A red regen_goldens fails the pins row; the dirty worktree is reused and committed later."""
    base, _remote = _make_repo(tmp_path, name='base')
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    head = _git(base, 'rev-parse', 'master')
    consumer, _consumer_remote = _make_consumer(
        tmp_path, name='consumer', old=old,
        regen_goldens='test "$PINS_OK" = 1 && echo golden > regenerated.txt')
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])
    monkeypatch.setenv('PINS_OK', '0')

    failed = ds.deploy_ship(base, ['feature'], push=True, pins=True,
                            worktree_root=tmp_path / 'pins-base-scratch',
                            claude_home=tmp_path / 'claude')

    assert not failed['ok']
    pins = _row(failed, 'pins')
    assert pins['result'] == 'failed' and pins['reason'] == 'pins_failed'
    head = failed['head']
    branch = f'ship-pins-{head[:12]}'
    worktree = tmp_path / 'pins-base-scratch' / 'consumer-ship-pins'
    assert worktree.is_dir()
    assert 'regenerated.txt' not in _git(consumer, 'ls-tree', '-r', '--name-only', branch)

    monkeypatch.setenv('PINS_OK', '1')
    resumed = ds.deploy_ship(base, None, push=True, resume=True, pins=True,
                             worktree_root=tmp_path / 'pins-base-scratch',
                             claude_home=tmp_path / 'claude')

    assert resumed['ok'], resumed['error']
    assert _row(resumed, 'pins')['result'] == 'ok'
    assert 'regenerated.txt' in _git(consumer, 'ls-tree', '-r', '--name-only', branch)

def test_dry_run_uv_commands_match_the_real_run(tmp_path, monkeypatch):
    """The pins dry run prints the exact uv lines the real run executes, header flags included."""
    base, _remote = _make_repo(tmp_path, name='base')
    old = _git(base, 'rev-parse', 'master')
    _git(base, 'remote', 'add', 'github', 'https://github.com/example/base')
    _feature(base)
    head = _git(base, 'rev-parse', 'master')
    consumer, _consumer_remote = _make_consumer(tmp_path, name='consumer', old=old)
    export = consumer / 'requirements-pinned.txt'
    export.write_text(
        '#    uv export --extra tools --output-file requirements-pinned.txt '
        '--no-emit-package clacoto\n' + export.read_text(encoding='utf-8'),
        encoding='utf-8')
    _git(consumer, 'add', '-A')
    _git(consumer, 'commit', '-qm', 'export header')
    log_path = tmp_path / 'fake-tools.log'
    monkeypatch.setenv('FAKE_TOOL_LOG', str(log_path))
    _fake_bins(tmp_path, monkeypatch)
    monkeypatch.setattr(dp, 'deploy_dependent_roots', lambda: [consumer])
    worktree_root = tmp_path / 'pins-base-scratch'

    dry = dp.deploy_ship_pins(str(base), worktree_root=worktree_root, dry_run=True)

    assert dry['ok'], dry['error']
    assert not worktree_root.exists()
    assert not log_path.exists()
    dry_uv = [one.split(' && ', 1)[1] for one in dry['rows'][0]['commands']
              if one.startswith('cd ') and ' && uv ' in one]
    assert len(dry_uv) == 2

    real = dp.deploy_ship_pins(str(base), worktree_root=worktree_root, dry_run=False)

    assert real['ok'], real['error']
    real_uv = [one for one in log_path.read_text(encoding='utf-8').splitlines()
               if one.startswith('uv ')]
    assert dry_uv == real_uv
    assert '--extra tools' in dry_uv[1]
    assert '--no-emit-package clacoto' in dry_uv[1]
    assert str(worktree_root) not in dry_uv[1]


def test_pinned_library_pushes_but_does_not_build_switch_or_restart(tmp_path, monkeypatch):
    """An installed consumer still on the old pin leaves only the library push and checks."""
    library, library_remote = _make_repo(tmp_path, name='clacoto')
    old = _git(library, 'rev-parse', 'master')
    _feature(library)
    consumer, _consumer_remote = _make_consumer(
        tmp_path, name='consumer', old=old, base_url=str(library_remote))
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'consumer@consumer',
                        _git(consumer, 'rev-parse', 'master'), '1.0.0', consumer)
    _fake_bins(tmp_path, monkeypatch)

    res = ds.deploy_ship(library, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert res['ok'], res['error']
    assert _git(library_remote, 'rev-parse', 'master') == res['head']
    assert _git(library_remote, 'tag', '--points-at', res['head'])
    data = Path(res['data_dir'])
    assert not (data / 'venvs' / 'current').exists()
    assert not any(one['step'] in ('build', 'check', 'switch', 'restart', 'publish')
                   for one in res['steps'])
    line = res['next']
    assert 'consumer' in line and old in line and 'clacoto' in line
    assert 'brings clacoto live' in line
    assert line in ds.deploy_ship_format(res)


def test_library_then_consumer_switch_once_with_the_new_pin(tmp_path, monkeypatch):
    """The library publishes without a switch; the consumer's release switches once with it."""
    library, library_remote = _make_release_repo(tmp_path, profile={})
    old = _git(library, 'rev-parse', 'master')
    _feature(library)
    consumer, _consumer_remote, _consumer_head = _make_release_package(
        tmp_path / 'consumer', 'consumer', '1.0.0', profile={})
    _pin_git_files(consumer, 'clacoto', str(library_remote), old)
    (consumer / 'tests').mkdir()
    (consumer / 'tests' / 'test_ok.py').write_text(
        'def test_ok():\n    assert True\n', encoding='utf-8')
    _git(consumer, 'add', '-A')
    _git(consumer, 'commit', '-qm', 'pin library')
    _git(consumer, 'push', '-q', 'origin', 'master')
    installed = tmp_path / 'installed-consumer'
    shutil.copytree(consumer, installed)
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'consumer@consumer',
                        _git(consumer, 'rev-parse', 'master'), '1.0.0', installed)
    _fake_bins(tmp_path, monkeypatch)
    switches = []
    real_switch = dw.claude_plugin_venv_release_switch

    def counted_switch(data_dir, stamp):
        switches.append(stamp)
        return real_switch(data_dir, stamp)

    monkeypatch.setattr(dw, 'claude_plugin_venv_release_switch', counted_switch)

    first = ds.deploy_ship(library, ['feature'], push=True,
                           worktree_root=tmp_path / 'base', claude_home=claude)

    assert first['ok'], first['error']
    assert switches == []
    library_head = first['head']
    assert _git(library_remote, 'rev-parse', 'master') == library_head

    _git(consumer, 'checkout', '-qb', 'bump-pin')
    _replace_pin_git_files(consumer, old, library_head)
    _git(consumer, 'add', '-A')
    _git(consumer, 'commit', '-qm', 'move the pin to the released library')
    _git(consumer, 'checkout', '-q', 'master')
    second = ds.deploy_ship(consumer, ['bump-pin'], push=True,
                            worktree_root=tmp_path / 'base', claude_home=claude)

    assert second['ok'], second['error']
    assert len(switches) == 1
    packages = {one['name']: one for one in second['release']['packages']}
    assert packages['clacoto']['commit'] == library_head
    assert ds._ship_current_stamp(second['data_dir']) == switches[0]


def test_a_plugin_goes_live_while_its_extensions_pin_an_older_one(tmp_path, monkeypatch):
    """The core is installed on its own: an extension built on an older core does not hold it."""
    core, core_remote = _make_release_repo(tmp_path, profile={})
    (core / '.claude-plugin').mkdir(exist_ok=True)
    if not (core / '.claude-plugin' / 'plugin.json').exists():
        (core / '.claude-plugin' / 'plugin.json').write_text(
            '{"name": "clacoto", "version": "0.1.0"}\n', encoding='utf-8')
        _git(core, 'add', '-A')
        _git(core, 'commit', '-qm', 'a plugin')
        _git(core, 'push', '-q', 'origin', 'master')
    old = _git(core, 'rev-parse', 'master')
    _feature(core)
    consumer, _consumer_remote = _make_consumer(
        tmp_path, name='consumer', old=old, base_url=str(core_remote))
    claude = tmp_path / 'claude'
    _add_registry_entry(claude, 'consumer@consumer',
                        _git(consumer, 'rev-parse', 'master'), '1.0.0', consumer)
    _fake_bins(tmp_path, monkeypatch)

    res = ds.deploy_ship(core, ['feature'], push=True,
                         worktree_root=tmp_path / 'base', claude_home=claude)

    assert res['ok'], res['error']
    assert 'pinned_library' not in res
    assert _row(res, 'switch')['result'] == 'ok'


def test_library_nobody_pins_ships_as_today(tmp_path, monkeypatch):
    """A library with no installed consumer pin builds and switches in the same run."""
    library, _remote = _make_repo(tmp_path, name='clacoto')
    _feature(library)
    _fake_bins(tmp_path, monkeypatch)

    res = ds.deploy_ship(library, ['feature'], push=True,
                         worktree_root=tmp_path / 'base',
                         claude_home=tmp_path / 'claude')

    assert res['ok'], res['error']
    assert _row(res, 'switch')['result'] == 'ok'
    assert 'pinned_library' not in res


def test_a_consumer_package_ships_as_today_while_it_pins_a_library(tmp_path, monkeypatch):
    """A package nobody pins releases even when it pins another library in its own files."""
    library, library_remote = _make_repo(tmp_path, name='clacoto')
    old = _git(library, 'rev-parse', 'master')
    consumer, _consumer_remote, _consumer_head = _make_release_package(
        tmp_path / 'consumer', 'consumer', '1.0.0', profile={})
    _pin_git_files(consumer, 'clacoto', str(library_remote), old)
    _git(consumer, 'add', '-A')
    _git(consumer, 'commit', '-qm', 'pin library')
    _git(consumer, 'push', '-q', 'origin', 'master')
    _fake_bins(tmp_path, monkeypatch)

    res = ds.deploy_ship(consumer, update=True, worktree_root=tmp_path / 'base',
                         claude_home=tmp_path / 'claude')

    assert res['ok'], res['error']
    assert _row(res, 'switch')['result'] == 'ok'
    assert 'pinned_library' not in res


def _pin_git_files(repo, name, url, rev, version='0.1.0'):
    """Write one git pin into the three files deploy_lint keeps in agreement."""
    repo = Path(repo)
    pyproject = repo / 'pyproject.toml'
    pyproject.write_text(
        pyproject.read_text(encoding='utf-8') +
        f'\n[tool.uv.sources]\n{name} = {{ git = "{url}", rev = "{rev}" }}\n',
        encoding='utf-8')
    (repo / 'requirements-pinned.txt').write_text(
        f'{name} @ git+{url}@{rev}\n', encoding='utf-8')
    (repo / 'uv.lock').write_text(
        f'version = 1\n\n[[package]]\nname = "{name}"\nversion = "{version}"\n'
        f'source = {{ git = "{url}?rev={rev}" }}\n', encoding='utf-8')


def _replace_pin_git_files(repo, old, new):
    """Move the pin in all three files from the old revision to the new one."""
    for rel in ('pyproject.toml', 'requirements-pinned.txt', 'uv.lock'):
        path = Path(repo) / rel
        path.write_text(path.read_text(encoding='utf-8').replace(old, new), encoding='utf-8')
