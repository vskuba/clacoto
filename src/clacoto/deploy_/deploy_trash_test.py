"""Tests for the shared trash move used by plugin cache and old environments.
Search: trash move test, restore trashed venv, explicit trash other volume, gio session bus test.
Documentation: deploy_env
"""
import os
import subprocess
import sys
from pathlib import Path
import pytest
import clacoto.deploy_.deploy_trash as dt


def test_trash_move_keeps_restore_information_and_collision_suffix(tmp_path):
    """The move writes a freedesktop trashinfo with the original path and never overwrites a name."""
    source = tmp_path / 'old'
    source.mkdir()
    (source / 'marker').write_text('old', encoding='utf-8')
    trash = tmp_path / 'Trash'
    trash.mkdir()
    report_dir = trash / 'files'
    report_dir.mkdir()
    (report_dir / 'old').mkdir()

    moved = dt.deploy_trash_move(source, trash, False, 1700000000)

    assert moved and not source.exists()
    target = trash / 'files' / 'old.1'
    assert (target / 'marker').read_text(encoding='utf-8') == 'old'
    info = (trash / 'info' / 'old.1.trashinfo').read_text(encoding='utf-8')
    assert f'Path={source.absolute()}' in info
    assert 'DeletionDate=2023-11-14T22:13:20' in info


def test_trash_move_restores_a_venv_and_its_interpreter_runs_at_the_old_path(tmp_path):
    """A trashed venv can be put back where it was, and its interpreter still finds its environment."""
    source = tmp_path / 'venvs' / '1.0.0@old'
    source.mkdir(parents=True)
    subprocess.run([sys.executable, '-m', 'venv', str(source)], check=True,
                   capture_output=True, timeout=120)
    python = source / 'bin' / 'python'
    before = subprocess.run([str(python), '-c', 'import sys; print(sys.prefix)'],
                            check=True, capture_output=True, text=True, timeout=60)
    trash = tmp_path / 'Trash'
    assert dt.deploy_trash_move(source, trash, False, 1700000000)
    target = trash / 'files' / source.name
    info = (trash / 'info' / f'{target.name}.trashinfo').read_text(encoding='utf-8')
    assert f'Path={source.absolute()}' in info
    source.parent.mkdir(parents=True, exist_ok=True)
    os.replace(target, source)
    after = subprocess.run([str(python), '-c', 'import sys; print(sys.prefix)'],
                           check=True, capture_output=True, text=True, timeout=60)
    assert after.returncode == 0 and before.stdout.strip() == after.stdout.strip() == str(source)


def test_trash_prepare_uses_volume_trash_without_gio_on_another_volume(tmp_path, monkeypatch):
    """Without gio, a desktop trash on another disk falls back to `.Trash-<uid>` there."""
    monkeypatch.setattr(dt.shutil, 'which', lambda name: None)
    source = tmp_path / 'source'
    source.mkdir()
    desktop = tmp_path / 'other'
    volume = tmp_path / 'volume-trash'
    monkeypatch.setenv('XDG_DATA_HOME', str(desktop))
    monkeypatch.setattr(dt, '_deploy_trash_volume_trash', lambda path: volume)
    monkeypatch.setattr(dt, '_deploy_trash_device',
                        lambda path: 2 if Path(path) == desktop / 'Trash' else 1)

    trash, use_gio = dt.deploy_trash_prepare(None, source)

    assert not use_gio and trash == volume
    assert (trash / 'files').is_dir() and (trash / 'info').is_dir()


def test_trash_prepare_refuses_an_explicit_trash_on_another_volume_without_gio(
        tmp_path, monkeypatch):
    """An explicit manual trash must be on the source disk when gio is not available."""
    monkeypatch.setattr(dt.shutil, 'which', lambda name: None)
    source = tmp_path / 'source'
    source.mkdir()
    monkeypatch.setattr(dt, '_deploy_trash_device',
                        lambda path: 1 if Path(path).is_relative_to(tmp_path / 'source') else 2)

    with pytest.raises(OSError, match='another disk'):
        dt.deploy_trash_prepare(tmp_path / 'Trash', source)


def test_trash_move_uses_gio_without_a_session_bus_and_keeps_local_vfs(
        tmp_path, monkeypatch):
    """The shared isolation gives gio no session bus and forces the local VFS in tests."""
    assert 'DBUS_SESSION_BUS_ADDRESS' not in os.environ
    assert os.environ.get('GIO_USE_VFS') == 'local'
    source = tmp_path / 'source'
    source.mkdir()
    trash = tmp_path / 'Trash'
    trash.mkdir()
    seen = []

    def fake_run(argv, **kwargs):
        seen.append((argv, kwargs.get('env') or {}))
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr(dt.shutil, 'which', lambda name: '/usr/bin/gio')
    monkeypatch.setattr(dt.subprocess, 'run', fake_run)

    assert dt.deploy_trash_move(source, trash, True, 1700000000)
    assert seen and seen[0][0] == ['gio', 'trash', str(source)]
    assert 'DBUS_SESSION_BUS_ADDRESS' not in seen[0][1]
    assert seen[0][1].get('GIO_USE_VFS') == 'local'
    assert (trash / 'files' / 'source').is_dir()
