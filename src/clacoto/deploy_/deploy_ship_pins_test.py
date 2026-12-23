"""Tests for `deploy_ship_pins`: consumer pin discovery, rewriting and idempotent resume."""
import json
import os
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

