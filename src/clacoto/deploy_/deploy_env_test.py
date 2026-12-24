"""Tests for `deploy_env`: list states and move only old environments by a person's command.
Search: old plugin environment tests, deploy_env list states, apply moves to trash, unknown named.
Documentation: deploy_env
"""
import json
import os
import time
from pathlib import Path
from urllib.parse import unquote
import pytest
import clacoto.deploy_.deploy_env as de
from claude_plugin import claude_plugin_venv


def test_listing_names_version_state_size_and_date(tmp_path, monkeypatch):
    """The listing shows each environment's version, state, size and date, and old survivors."""
    data = _data(tmp_path)
    _generation(data, '1.0.0@current', 100)
    _generation(data, '1.0.0@previous', 1)
    _generation(data, '1.0.0@live', 50)
    _generation(data, '1.0.0@newest', 40)
    _generation(data, '1.0.0@second', 30)
    _generation(data, '1.0.0@oldest', 20)
    _generation(data, '1.0.0@unknown', 10, listed=False)
    _write_release(data, '1.0.0@current', previous='1.0.0@previous')
    monkeypatch.setattr(claude_plugin_venv, '_venv_live_generations',
                        lambda data: {'1.0.0@live'})

    report = de.deploy_env_sweep(data_dir=str(data))

    assert not report['error'], report
    states = {row['name']: row['state'] for row in report['rows']}
    assert states['1.0.0@current'] == 'current'
    assert states['1.0.0@previous'] == 'previous'
    assert states['1.0.0@live'] == 'used by a process'
    assert states['1.0.0@newest'] == 'old'
    assert states['1.0.0@second'] == 'old'
    assert states['1.0.0@oldest'] == 'old'
    assert states['1.0.0@unknown'] == 'unknown'
    row = next(one for one in report['rows'] if one['name'] == '1.0.0@oldest')
    assert row['version'] == '1.0.0'
    assert row['bytes'] > 0 and row['date']
    assert report['would_move'] == ['1.0.0@oldest']
    text = de.deploy_env_format(report)
    assert '1.0.0@oldest' in text and 'version 1.0.0' in text
    assert 'cct deploy_.deploy_env --apply' in text


def test_apply_moves_only_old_and_keeps_protected(tmp_path, monkeypatch):
    """Apply trashes the old environment beyond the survivors and keeps the rest."""
    data = _data(tmp_path)
    _generation(data, '1.0.0@current', 100)
    _generation(data, '1.0.0@previous', 1)
    _generation(data, '1.0.0@live', 50)
    _generation(data, '1.0.0@newest', 40)
    _generation(data, '1.0.0@second', 30)
    _generation(data, '1.0.0@oldest', 20)
    _generation(data, '1.0.0@unknown', 10, listed=False)
    _write_release(data, '1.0.0@current', previous='1.0.0@previous')
    monkeypatch.setattr(claude_plugin_venv, '_venv_live_generations',
                        lambda data: {'1.0.0@live'})
    trash = tmp_path / 'Trash'

    report = de.deploy_env_sweep(data_dir=str(data), apply=True, trash_dir=str(trash))

    assert report['moved'] == ['1.0.0@oldest'], report
    for name in ('current', 'previous', 'live', 'newest', 'second', 'unknown'):
        assert (data / 'venvs' / f'1.0.0@{name}').is_dir()
    assert not (data / 'venvs' / '1.0.0@oldest').exists()
    assert (trash / 'files' / '1.0.0@oldest').is_dir()
    info = (trash / 'info' / ('1.0.0@oldest' + '.trashinfo')).read_text(encoding='utf-8')
    assert f'Path={data / "venvs" / "1.0.0@oldest"}' in unquote(info)


def test_unknown_moves_only_when_named(tmp_path):
    """A directory without a release list stays on a bare apply and moves when named."""
    data = _data(tmp_path)
    _generation(data, '1.0.0@current', 100)
    unknown = _generation(data, '1.0.0@unknown', 1, listed=False)
    trash = tmp_path / 'Trash'

    first = de.deploy_env_sweep(data_dir=str(data), apply=True, trash_dir=str(trash))
    assert first['moved'] == [] and unknown.is_dir()

    second = de.deploy_env_sweep(data_dir=str(data), apply=True,
                                 names=['1.0.0@unknown'], trash_dir=str(trash))
    assert second['moved'] == ['1.0.0@unknown'], second
    assert not unknown.exists()


def test_named_current_previous_and_live_never_move_a_named_newest_does(tmp_path, monkeypatch):
    """Even named, the protected states stay; one of the two newest leaves when a person names it."""
    data = _data(tmp_path)
    _generation(data, '1.0.0@current', 100)
    _generation(data, '1.0.0@previous', 1)
    _generation(data, '1.0.0@live', 50)
    _generation(data, '1.0.0@newest', 40)
    _generation(data, '1.0.0@second', 30)
    _write_release(data, '1.0.0@current', previous='1.0.0@previous')
    monkeypatch.setattr(claude_plugin_venv, '_venv_live_generations',
                        lambda data: {'1.0.0@live'})
    names = ['1.0.0@current', '1.0.0@previous', '1.0.0@live',
             '1.0.0@newest', '1.0.0@second']

    report = de.deploy_env_sweep(data_dir=str(data), apply=True, names=names,
                                 trash_dir=str(tmp_path / 'Trash'))

    assert sorted(report['moved']) == ['1.0.0@newest', '1.0.0@second']
    assert [name for name in names if (data / 'venvs' / name).is_dir()] == names[:3]


def test_build_lock_held_moves_nothing(tmp_path):
    """A held build lock is unknown: listing works but even apply moves nothing."""
    data = _data(tmp_path)
    _generation(data, '1.0.0@current', 100)
    _generation(data, '1.0.0@newest', 40)
    _generation(data, '1.0.0@second', 30)
    old = _generation(data, '1.0.0@oldest', 20)
    lock = claude_plugin_venv._venv_lock_file(data)
    assert claude_plugin_venv._venv_lock_acquire(lock, 0)
    try:
        report = de.deploy_env_sweep(data_dir=str(data), apply=True,
                                     trash_dir=str(tmp_path / 'Trash'))
    finally:
        claude_plugin_venv._venv_lock_release(lock)
    assert 'build lock' in report['error'] and old.is_dir()
    assert report['moved'] == [] and report['would_move'] == []


def test_unreadable_current_link_moves_nothing(tmp_path):
    """Without a readable current link no environment is known enough to move."""
    data = _data(tmp_path)
    (data / 'venvs' / 'current').unlink()
    old = _generation(data, '1.0.0@oldest', 20)

    report = de.deploy_env_sweep(data_dir=str(data), apply=True,
                                 trash_dir=str(tmp_path / 'Trash'))

    assert 'current link' in report['error']
    assert old.is_dir() and report['moved'] == []


def test_unreadable_process_table_moves_nothing(tmp_path, monkeypatch):
    """An unavailable process table is unknown: nothing moves."""
    data = _data(tmp_path)
    _generation(data, '1.0.0@current', 100)
    _generation(data, '1.0.0@newest', 40)
    _generation(data, '1.0.0@second', 30)
    old = _generation(data, '1.0.0@oldest', 20)
    monkeypatch.setattr(claude_plugin_venv, '_venv_live_generations', lambda data: None)

    report = de.deploy_env_sweep(data_dir=str(data), apply=True,
                                 trash_dir=str(tmp_path / 'Trash'))

    assert 'process table' in report['error']
    assert old.is_dir() and report['moved'] == []


def test_process_is_asked_again_right_before_each_move(tmp_path, monkeypatch):
    """A process that starts using an environment between moves keeps that environment."""
    data = _data(tmp_path)
    _generation(data, '1.0.0@current', 100)
    _generation(data, '1.0.0@newest', 40)
    _generation(data, '1.0.0@second', 30)
    _generation(data, '1.0.0@old1', 20)
    later = _generation(data, '1.0.0@old2', 10)
    calls = []

    def live_now(_data):
        calls.append(1)
        if len(calls) <= 2:
            return set()
        return {'1.0.0@old2'}

    monkeypatch.setattr(claude_plugin_venv, '_venv_live_generations', live_now)

    report = de.deploy_env_sweep(data_dir=str(data), apply=True,
                                 trash_dir=str(tmp_path / 'Trash'))

    assert report['moved'] == ['1.0.0@old1'], report
    assert later.is_dir()
    assert len(calls) >= 3
    row = next(one for one in report['rows'] if one['name'] == '1.0.0@old2')
    assert row['state'] == 'used by a process'


def _data(tmp_path):
    """A plugin data directory whose current generation is a complete release environment."""
    data = tmp_path / 'data'
    venvs = data / 'venvs'
    venvs.mkdir(parents=True)
    target = venvs / '1.0.0@current'
    _generation(data, '1.0.0@current', 100)
    (venvs / 'current').symlink_to(target.name)
    return data


def _generation(data, name, mtime, listed=True):
    """Create one minimal generation, with or without a matching release list."""
    target = data / 'venvs' / name
    (target / 'bin').mkdir(parents=True, exist_ok=True)
    (target / 'bin' / 'python').write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    (target / 'bin' / 'python').chmod(0o755)
    (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_ACTIVE_STAMP_FILE).write_text(
        name, encoding='utf-8')
    if listed:
        (target / claude_plugin_venv.CLAUDE_PLUGIN_VENV_RELEASE_FILE).write_text(
            json.dumps({'stamp': name, 'packages': [], 'locked': {}}), encoding='utf-8')
    os.utime(target, (mtime, mtime))
    return target


def _write_release(data, stamp, previous=''):
    """Write the release list for `stamp` with an optional previous generation."""
    path = data / 'releases' / f'{stamp}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'stamp': stamp, 'previous': previous}), encoding='utf-8')

