"""`project_run_artifact_test`: the run file is never overwritten, the rights are 0600/0700, the name follows the environment.

The directories are temporary; for the default directory HOME and the project name are substituted,
so the check does not depend on the machine. The values in payload are invented.
"""
import json
import stat

import pytest

from clacoto.project_.project_run_artifact import PROJECT_RUN_TRIES, project_run_dir, project_run_save


def test_save_writes_file_and_returns_path(tmp_path):
    path = project_run_save({'status': 200}, cmd='deposit', runs_dir=str(tmp_path / 'runs'))
    assert path.parent == tmp_path / 'runs'
    assert '-deposit-' in path.name and path.suffix == '.json'
    record = json.loads(path.read_text(encoding='utf-8'))
    assert record['status'] == 200 and record['saved_at']


def test_save_twice_never_overwrites(tmp_path):
    first = project_run_save({'n': 1}, runs_dir=str(tmp_path))
    second = project_run_save({'n': 2}, runs_dir=str(tmp_path))
    assert first != second and first.is_file()
    assert json.loads(first.read_text(encoding='utf-8'))['n'] == 1


def test_save_keeps_file_private(tmp_path):
    path = project_run_save({'secret': 'x'}, runs_dir=str(tmp_path / 'runs'))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_save_non_dict_payload_wraps(tmp_path):
    path = project_run_save(['a'], runs_dir=str(tmp_path))
    assert json.loads(path.read_text(encoding='utf-8'))['payload'] == ['a']


def test_save_sanitizes_cmd(tmp_path):
    path = project_run_save({}, cmd='brand api call/../x', runs_dir=str(tmp_path))
    assert '/' not in path.name and 'call' in path.name


def test_save_exhausted_names_raises(tmp_path, monkeypatch):
    """The uuid is fixed — every attempt aims at one name, the directory is "taken"."""
    import clacoto.project_.project_run_artifact as mod

    class Fixed:
        hex = 'deadbeef' * 4

    monkeypatch.setattr(mod.uuid, 'uuid4', lambda: Fixed())
    monkeypatch.setattr(mod, 'PROJECT_RUN_TRIES', 1)
    project_run_save({}, cmd='run', runs_dir=str(tmp_path))
    with pytest.raises(RuntimeError):  # a single attempt aims at the taken name again
        project_run_save({}, cmd='run', runs_dir=str(tmp_path))


def test_run_dir_uses_home_and_project_name(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CLACOTO_NAME', 'shoply')
    assert project_run_dir() == tmp_path / '.cache' / 'shoply' / 'runs'


def test_run_dir_falls_back_to_checkout_name(monkeypatch, tmp_path):
    import clacoto.project_.project_run_artifact as mod
    monkeypatch.delenv('CLACOTO_NAME', raising=False)
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(mod, 'project_keys_root', lambda root=None: tmp_path / 'acme')
    assert project_run_dir() == tmp_path / '.cache' / 'acme' / 'runs'
